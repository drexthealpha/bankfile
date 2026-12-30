"""End to end on Stellar testnet: the real server, the real contract, the real pages.

    python tests/passkey/run.py PATH-OF-CHROME WORK-FOLDER        about 7 minutes
    python tests/passkey/run.py PATH-OF-CHROME WORK-FOLDER bank   about 2 minutes: from a paid invoice to the supplier's bank

The passkey device is Chromium's virtual authenticator. It stands in for a phone."""

import hashlib
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

import requests
from stellar_sdk import Asset, InvokeHostFunction, Keypair, TransactionBuilder, scval
from stellar_sdk import xdr as X
from stellar_sdk.auth import authorization_payload_hash, build_authorization_preimage
from stellar_sdk.exceptions import PrepareTransactionException
from waitress.server import create_server

HERE = Path(__file__).resolve().parent
SERVER = HERE.parents[1] / "server"
sys.path[:0] = [str(HERE), str(SERVER), str(SERVER / "tests")]
from browser import Browser
from helpers import OWN, People, pain

from bankfile.__main__ import check_name
from bankfile.ledger import passkeys
from bankfile.ledger.soroban import SorobanLedger
from bankfile.ledger.testnet import BASE_FEE, FRIENDBOT, PASSPHRASE, lumens
from bankfile.service import Company, Problem, Service
from bankfile.store import Store
from bankfile.web import create_app, create_pages

WASM = Path(os.environ.get("BANKFILE_WASM", HERE.parents[1] / "contract/wasm/bankfile.wasm"))
CHANGE_WAIT = 20  # seconds; short, so that the test can see it end
UNIT = 100  # cents
NAMES = {
    "DE89370400440532013000": "Asha Metals",
    "FR1420041010050500013M02606": "Bo Tools",
    "BE68539007547034": "Cora Paints",
    "GB82WEST12345698765432": "Dan Cables",
}
rows, seconds = [], {}


def check(name, ok, detail=""):
    rows.append((bool(ok), name))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def refusal(work, *args):
    """The refusal's text, or "" if it was allowed."""
    try:
        work(*args)
    except (Problem, SystemExit) as why:
        return str(why)
    return ""


class Office:
    """The company: its people, the contract, and the web server at one name. Starting again rereads everything from disk."""

    def __init__(self, folder, asset=""):
        self.folder, self.asset = Path(folder), asset
        self.start("localhost")
        self.people = People(self.service)
        self.service.people.open_account("ben")
        for account, name in NAMES.items():
            self.service.suppliers.of_account(account, name)

    def start(self, name, port=9771):
        self.service = Service(
            Store(self.folder / "db"),
            SorobanLedger(self.folder, WASM, change_wait=CHANGE_WAIT, asset=self.asset),
            Company("c1", "Test Buyer", OWN, "USD" if self.asset == "USDC" else "EUR", 10**7, b"s" * 32),
            75,
        )
        self.ledger, self.wallets = self.service.ledger, self.service.wallets
        check_name(self.service.store, f"http://{name}")
        if hasattr(self, "people"):
            self.people.service = self.service
        self.port, self.url, self.api = port, f"http://{name}:{port}", f"http://localhost:{port + 1}"
        apps = ((create_pages(), port), (create_app(self.service, pages=self.url), port + 1))
        self.web = [create_server(app, host="127.0.0.1", port=at, threads=8) for app, at in apps]
        for one in self.web:
            threading.Thread(target=one.run, daemon=True).start()

    def stop(self):
        for one in self.web:
            one.close()
        time.sleep(2)  # its thread lets go of the port only when it next looks up

    def pay(self, supplier, amount, date="2026-01-02"):
        """One line through the whole server. Returns its state afterwards."""
        self.count = getattr(self, "count", 0) + 1
        file_id = self.service.files.upload(
            "ana",
            "f.xml",
            pain(
                [(supplier.id, supplier.name, f"{amount}.00", f"INV-{self.count}", self.service.company.currency)],
                msg=f"M{self.count}",
                date=date,
            ),
        )
        if self.people.states(file_id) == [("ready", None)]:
            self.people.signs("ben", "approve", self.service.batches.make("ana", file_id))
        return self.people.lines(file_id)[0]

    def linked(self, supplier):
        return self.ledger.payee(bytes.fromhex(self.service.suppliers.get(supplier.id)["payee_hash"]))

    # ---- calls made by hand, to test the chain and not our pages ----

    def ask(self, func, entries=()):
        source = self.ledger._account(self.ledger._key("sender").public_key)[0]
        entries = [X.SorobanAuthorizationEntry.from_xdr(e) for e in entries]
        return (
            TransactionBuilder(source, PASSPHRASE, BASE_FEE)
            .append_operation(InvokeHostFunction(func, entries))
            .set_timeout(60)
            .build()
        )

    def entry_of(self, func, wallet):
        found = self.ledger.rpc.simulate_transaction(self.ask(func)).results[0].auth
        return next(e for e in found if passkeys.signer_of(X.SorobanAuthorizationEntry.from_xdr(e)) == wallet)

    def force(self, func, wrong, right):
        """Sends a wrongly signed call without a passing dry run, with the budget of the rightly signed one."""
        ready = self.ledger.rpc.simulate_transaction(self.ask(func, [right]))
        tx = self.ledger.rpc.prepare_transaction(self.ask(func, [wrong]), ready)
        tx.sign(self.ledger._key("sender"))
        sent = self.ledger.rpc.send_transaction(tx)
        return f"{self.ledger.rpc.poll_transaction(sent.hash, max_attempts=40).status.name} {sent.hash}"

    def accepts(self, func, entry):
        try:
            self.ledger.rpc.prepare_transaction(self.ask(func, [entry]))
            return True
        except PrepareTransactionException:
            return False


class Supplier:
    """What a supplier does, through the real pages. One test device plays everyone's phone, so it holds only the passkeys of
    whoever is using it."""

    others = {}

    def __init__(self, office, browser, account):
        self.office, self.browser, self.id, self.name = office, browser, account, NAMES[account]
        self.wallet, self.mine = None, set()

    def press(self, button, must_work=True):
        """Presses a button of the supplier's pages. Returns what the page says when it does not work, or ""."""
        page, start = self.browser.page, time.time()
        page.get_by_role("button", name=button, exact=True).click()
        page.wait_for_timeout(200)
        while page.locator("button [role=status]").count():
            page.wait_for_timeout(100)
        why = page.locator("[role=alert].text-destructive")
        why = f"Stopped: {why.first.inner_text()}" if why.count() else ""
        if not why:
            seconds.setdefault(button, round(time.time() - start, 1))
        elif must_work:
            raise RuntimeError(f"{self.name} {button}: {why}")
        return why

    def press_there(self, button, must_work=True):
        """The same on the recovery page, which stands alone."""
        took, status = self.browser.click(button), self.browser.text("#status")
        if not status.startswith("Stopped"):
            seconds.setdefault(button, took)
        elif must_work:
            raise RuntimeError(f"{self.name} {button}: {status}")
        return status

    def open(self, url):
        held = self.browser.passkeys()
        for passkey in held.keys() - self.mine:
            self.others[passkey] = held[passkey]
            self.browser.forget(passkey)
        for missing in self.mine - held.keys():
            self.browser.give(self.others.pop(missing))
        self.browser.open(url)

    def open_link(self):
        """A colleague says who was ordered from, and the supplier opens the link."""
        people = self.office.people
        self.token = people.sends_link(self.id)
        code = people.codes[self.token].secret
        self.open(f"{self.office.url}/?{self.token[:6]}#/supplier/{self.token}.{code}?server={self.office.api}")

    def create(self, must_work=True):
        before = self.browser.passkeys().keys()
        status = self.press("Make my wallet", must_work)
        self.mine = self.browser.passkeys().keys() - before
        row = self.office.service.wallets._row(self.passkey_id())
        self.wallet = row and row["address"]
        return status

    def passkey_id(self):
        return self.office.service.store.one(
            "SELECT passkey FROM wallets WHERE supplier_id=? ORDER BY rowid DESC", self.id
        )[0]

    def link(self):
        self.press("Pay me here")
        return self.wallet if self.office.linked(self) == self.wallet else ""

    def open_wallet(self, must_work=True):
        """The wallet page without the private link."""
        self.open(f"{self.office.url}/?{time.time()}#/supplier?server={self.office.api}")
        return self.press("Open my wallet", must_work)

    def make_key(self):
        self.browser.page.get_by_role("button", name="Make a recovery key").click()
        return self.browser.page.locator("dt:text-is('Recovery key') + dd").inner_text()

    def recover(self, url, kind, value=None, must_work=True):
        self.open(url)
        self.browser.page.click(f"[value={kind}]")
        self.browser.type("#wallet", self.wallet)
        self.browser.type("#token", self.office.ledger.state["token"])
        if value:
            self.browser.type(f"#{kind}", value)
        return self.press_there("#check", must_work)

    def move(self, to, amount):
        self.browser.type("#to", to)
        self.browser.type("#amount", str(amount))
        return self.act("#move")

    def act(self, button):
        """A recovery button."""
        before, held = self.balance(), self.browser.passkeys().keys()
        status = self.press_there(button)
        self.mine = self.mine | (self.browser.passkeys().keys() - held)
        return before - self.balance(), status

    def balance(self):
        return self.office.ledger.holds(self.wallet)


STORED = """
    const all = [JSON.stringify(localStorage), JSON.stringify(sessionStorage), document.cookie];
    for (const { name } of await indexedDB.databases()) {
        const db = await new Promise((ok) => { indexedDB.open(name).onsuccess = (e) => ok(e.target.result); });
        for (const store of db.objectStoreNames) all.push(JSON.stringify(await new Promise((ok) => {
            db.transaction(store).objectStore(store).getAll().onsuccess = (e) => ok(e.target.result); })));
        db.close();
    }
    return all.join(' ');"""


def transfer(office, wallet, to, cents):
    return X.HostFunction(
        X.HostFunctionType.HOST_FUNCTION_TYPE_INVOKE_CONTRACT,
        invoke_contract=X.InvokeContractArgs(
            scval.to_address(office.ledger.state["token"]).address,
            scval.to_symbol("transfer").sym,
            [scval.to_address(wallet), scval.to_address(to), scval.to_int128(cents * 10**5)],
        ),
    )


def sign_with_key(asked, until, wallet, rule, key, claimed):
    """Signs a wallet call with `key` while claiming to be `claimed`. Written apart from the page's own code, so it also
    checks that code."""
    entry = X.SorobanAuthorizationEntry.from_xdr(asked)
    payload = authorization_payload_hash(build_authorization_preimage(entry, until, PASSPHRASE))
    digest = hashlib.sha256(
        scval.to_struct(
            {
                "account": scval.to_address(wallet),
                "context_rule_ids": scval.to_vec([scval.to_uint32(rule)]),
                "signature_payload": scval.to_bytes(payload),
            }
        ).to_xdr_bytes()
    ).digest()
    signer = scval.to_vec(
        [scval.to_symbol("External"), scval.to_address(passkeys.KEY_VERIFIER), scval.to_bytes(claimed)]
    )
    plain = entry.credentials.address or entry.credentials.address_v2
    plain.signature_expiration_ledger = X.Uint32(until)
    plain.signature = scval.to_struct(
        {
            "context_rule_ids": scval.to_vec([scval.to_uint32(rule)]),
            "signers": X.SCVal(
                X.SCValType.SCV_MAP, map=X.SCMap([X.SCMapEntry(signer, scval.to_bytes(key.sign(digest)))])
            ),
        }
    )
    return entry.to_xdr()


def sign_up_with_key(office, browser, asha, shop):
    asha.open_link()
    asha.create()
    check("wallet made with a passkey", len(asha.mine) == 1 and asha.wallet[0] == "C", asha.wallet)
    tx = asha.link()
    check("the supplier's passkey and the code in the link let the wallet in", tx, tx)
    browser.sent.clear()
    secret = asha.make_key()
    with browser.page.expect_download() as saved:
        browser.page.get_by_role("button", name="Save the page that uses it").click()
    saved.value.save_as(office.folder / "saved-recover.html")
    browser.type("#end", "WRONG1")
    slip = asha.press("I kept it. Turn it on", must_work=False)
    browser.type("#end", secret[-6:])
    asha.press("I kept it. Turn it on")
    raw = Keypair.from_secret(secret).raw_secret_key()
    forms = [secret, raw.hex(), X.Hash(raw).to_xdr().rstrip("=")]
    disk = b"".join(p.read_bytes() for p in office.folder.glob("db*")).decode("latin-1")
    places = [*browser.sent, browser.run(STORED), disk, browser.page.content()]
    check(
        "recovery key shown once: not sent, not stored, gone from the page",
        any("/relay" in s for s in browser.sent)
        and not any(f in text for f in forms for text in places)
        and "last 6" in slip,
        f"{len(browser.sent)} requests read",
    )
    check("the backup is on chain", office.ledger.has_backup(asha.wallet))
    paid = office.pay(asha, 125)
    check("the server paid the wallet 125, above the limit without a backup", asha.balance() == 125 * UNIT, paid["tx"])
    asha.open_wallet()
    browser.type("#to", shop)
    browser.type("#amount", "1.250")  # one, or a thousand? Nothing is sent
    unclear = asha.press("Send", must_work=False)
    browser.type("#amount", "25,00")
    text = asha.press("Send")
    check("passkey spent 25, without the private link", "1250.00" in unclear and asha.balance() == 100 * UNIT, text)
    return Keypair.from_secret(secret)


def wrong_passkey(office, browser, asha, shop):
    stranger = browser.run("""
        const c = await navigator.credentials.create({ publicKey: { challenge: new Uint8Array(32),
          rp: { id: location.hostname, name: 'x' }, user: { id: new Uint8Array([7]), name: 'x', displayName: 'x' },
          pubKeyCredParams: [{ type: 'public-key', alg: -7 }], authenticatorSelection: { userVerification: 'required' } } });
        return c.id;""")
    func = transfer(office, asha.wallet, shop, UNIT)
    asked = office.entry_of(func, asha.wallet)
    right, wrong = (
        browser.run(
            """
        const { kit } = window.supplierWallet, real = kit.webAuthn;
        await kit.connectWallet();
        if (args[1]) kit.webAuthn = { startAuthentication: ({ optionsJSON }) => real.startAuthentication(
            { optionsJSON: { ...optionsJSON, allowCredentials: [{ id: args[1], type: 'public-key' }] } }) };
        try { return await kit.signAuthEntry(args[0], { contextRuleIds: [0] }); } finally { kit.webAuthn = real; }""",
            asked,
            who,
        )
        for who in (None, stranger)
    )
    dry, before = office.accepts(func, wrong), asha.balance()
    bad = office.force(func, wrong, right)
    kept = asha.balance() == before
    good = office.wallets.pay_fee(func.to_xdr(), [right])
    check(
        "wrong passkey refused by the chain, same call with the right one accepted",
        not dry and bad.startswith("FAILED") and kept and asha.balance() == before - UNIT,
        f"{bad}; right {good}",
    )


def sign_up_again(office, browser, bo):
    bo.open_link()
    bo.create()
    tx = bo.link()
    secret = bo.make_key()
    browser.type("#end", secret[-6:])
    bo.press("I kept it. Turn it on")
    office.pay(bo, 50)
    check("a second supplier with a recovery key", tx and office.ledger.has_backup(bo.wallet), tx)
    return Keypair.from_secret(secret)


def sign_up_without_backup(office, browser, cora):
    cora.open_link()
    cora.create()
    cora.link()
    shown = browser.page.inner_text("main")
    paid, held = office.pay(cora, 60), office.pay(cora, 41)
    check(
        "no backup: the page says what can be lost, 60 is paid, 41 more is held",
        "nobody can open the wallet" in shown
        and "100.00" in shown
        and (paid["state"], held["state"], held["hold"]) == ("paid", "held", "backup")
        and cora.balance() == 60 * UNIT,
        held["reason"],
    )
    cora.open_wallet()
    browser.type("#end", cora.make_key()[-6:])
    cora.press("I kept it. Turn it on")
    office.service.judging.check_lines()
    line = office.service.store.one("SELECT * FROM lines WHERE id=?", held["id"])
    check("the backup is added later, and the held line becomes ready by itself", line["state"] == "ready")


def used_and_crashed(office, browser, asha, dan):
    check("a used link says so", "has been used" in refusal(office.wallets.for_invite, asha.token))
    dan.open_link()
    real = office.ledger.outcome  # the server loses the network after sending the new wallet

    def lost(prepared):
        raise OSError("test: network lost")

    office.ledger.outcome = lost
    status = dan.create(must_work=False)
    office.ledger.outcome = real
    time.sleep(10)
    port = office.port
    office.stop()
    office.start("localhost", port)
    info = office.wallets.for_invite(dan.token)
    check(
        "crash while making a wallet: found again after a restart",
        info["step"] == "link" and info["wallet"],
        f"page said: {status}",
    )


def phone_lost(office, asha, key, saved, shop):
    """The phone and the company's server are both gone."""
    asha.mine = set()
    port, ledger = office.port, office.ledger
    office.stop()
    wrong = asha.recover(saved, "key", Keypair.random().secret, must_work=False)
    func = transfer(office, asha.wallet, shop, UNIT)
    asked, until = office.entry_of(func, asha.wallet), ledger.latest_ledger() + 100
    good, bad = (sign_with_key(asked, until, asha.wallet, 1, k, key.raw_public_key()) for k in (key, Keypair.random()))
    before, forced = asha.balance(), office.force(func, bad, good)
    check(
        "wrong backup refused by the page and by the chain",
        "cannot open" in wrong and forced.startswith("FAILED") and asha.balance() == before,
        f"{wrong} {forced}",
    )
    asha.recover(saved, "key", key.secret)
    asha.press_there("#friendbot")
    moved, text = asha.move(shop, 10)
    check("phone lost, server off: the recovery key alone moved money out", moved == 10 * UNIT, text)
    office.start("localhost", port)
    asha.recover(f"{office.url}/recover.html?server={office.api}", "key", key.secret)
    _, added = asha.act("#add-passkey")
    asha.recover(f"{office.url}/recover.html?server={office.api}", "passkey")
    moved, text = asha.move(shop, 5)
    check("phone lost: the recovery key added a new passkey, and it spent", moved == 5 * UNIT, f"{added} {text}")


def name_changed(office, asha, key, bo, bo_key, saved, shop):
    port = office.port
    office.stop()
    blocked = refusal(office.start, "new.localhost", port)
    check("server warns before it starts under a new name", "will not work at new.localhost" in blocked, blocked)
    os.environ["BANKFILE_ACCEPT_NEW_NAME"] = "1"
    office.start("new.localhost", port)
    old = []
    for supplier in (asha, bo):
        old.append(supplier.open_wallet(must_work=False))
    check("name changed: old passkeys do not work", all(o.startswith("Stopped") for o in old), old)
    for supplier, kind, value in ((asha, "key", key.secret), (bo, "key", bo_key.secret)):
        supplier.recover(saved, kind, value)
        if supplier is bo:  # Asha's key has lumens from before
            supplier.press_there("#friendbot")
        moved, text = supplier.move(shop, 10)
        check(f"name changed: backup alone moved money out ({kind})", moved == 10 * UNIT, text)
        supplier.mine = set()
        supplier.recover(f"{office.url}/recover.html?server={office.api}", kind, value)
        _, added = supplier.act("#add-passkey")
        supplier.recover(f"{office.url}/recover.html?server={office.api}", "passkey")
        moved, text = supplier.move(shop, 5)
        check(f"name changed: backup added a new passkey, and it spent ({kind})", moved == 5 * UNIT, f"{added} {text}")


def address_change(office, cora):
    """Cora lost the phone: a new wallet for later payments."""
    old = cora.wallet
    cora.mine = set()
    cora.open_link()
    cora.create()
    cora.press("Pay me here")
    office.service.supplier_page.finish_changes()
    waiting = office.linked(cora)
    time.sleep(CHANGE_WAIT + 8)
    office.service.supplier_page.finish_changes()
    check(
        "a supplier who is paid already: the new wallet counts only after the wait",
        waiting == old and office.linked(cora) == cora.wallet != old,
        cora.wallet,
    )


def buy_coins(office, cents):
    """The company buys its coins on Stellar's own exchange, with test lumens."""
    buyer, ledger = Keypair.random(), office.ledger
    requests.get(FRIENDBOT, params={"addr": buyer.public_key}, timeout=90).raise_for_status()
    coin = Asset(*ledger.state["asset"].split(":"))
    tx = TransactionBuilder(ledger.rpc.load_account(buyer.public_key), PASSPHRASE, BASE_FEE).set_timeout(60)
    tx.append_change_trust_op(coin)
    tx.append_path_payment_strict_receive_op(buyer.public_key, Asset.native(), "2000", coin, f"{cents / 100:.2f}", [])
    tx = tx.build()
    tx.sign(buyer)
    ledger.rpc.poll_transaction(ledger.rpc.send_transaction(tx).hash, max_attempts=40)
    source = ledger.rpc.load_account(buyer.public_key)
    tx = TransactionBuilder(source, PASSPHRASE, BASE_FEE).set_timeout(60)
    tx.append_operation(InvokeHostFunction(transfer(office, buyer.public_key, ledger.state["contract"], cents)))
    tx = ledger.rpc.prepare_transaction(tx.build())
    tx.sign(buyer)
    ledger.rpc.poll_transaction(ledger.rpc.send_transaction(tx).hash, max_attempts=40)


def to_the_bank(folder):
    """The company pays an invoice, and the supplier has the money at its bank. The bank service is Stellar's test service."""
    office, browser = Office(folder, "USDC"), Browser(sys.argv[1])
    page = browser.page
    try:
        buy_coins(office, 9 * UNIT)
        asha = Supplier(office, browser, next(iter(NAMES)))
        asha.open_link()
        asha.create()
        asha.link()
        later = office.pay(asha, 2, time.strftime("%Y-%m-%d", time.gmtime(time.time() + 60 * 86400)))
        check(
            "a bill that is due in 60 days is approved, and waits", later["state"] == "batched" and not asha.balance()
        )
        asha.open(f"{office.url}/?later#/supplier/{asha.token}?server={office.api}")
        page.locator("[id^=take]").fill("1")
        asha.press("Get paid now")
        office.people.signs("ben", "early", later["id"])
        check("the supplier offers with a fingerprint to take 1.00 now, and has it", asha.balance() == UNIT)
        later = office.pay(asha, 1, time.strftime("%Y-%m-%d", time.gmtime(time.time() + 60 * 86400)))
        asha.open(f"{office.url}/?pass#/supplier/{asha.token}?server={office.api}")
        own = "CC7EKIHQP3TN4CARQDND6CEOY2UXLWWC2X5GHTD5NLAT7BG5GPZIOM3F"  # any contract can hold the coin
        page.locator("[id^=to]").fill(own)
        page.locator("[id^=part]").fill("0.40")
        asha.press("Pay my own supplier with this bill")
        parts = office.service.batches.passed_on(later["id"])
        check("the supplier pays another with 0.40 of a bill, with a fingerprint", parts == [{"to": own, "cents": 40}])
        paid = office.pay(asha, 7)
        check("the company pays the invoice with 7.00 of Circle's test USDC", asha.balance() == 8 * UNIT, paid["tx"])
        asha.open_wallet()
        check("the wallet says how much of what is in it", page.inner_text("h1") == "USD 8.00", page.inner_text("h1"))
        page.locator("#amount").first.fill("8")
        browser.sent.clear()
        with page.context.expect_page() as other:
            page.get_by_role("button", name="Send to my bank", exact=True).click()
        service, account = other.value, "DE89370400440532013000"
        service.wait_for_selector("#account")
        check("the service's own page asks for the bank details", "stellar.org" in service.url.split("?")[0])
        details = {
            "amount": "8",
            "name": "Asha",
            "surname": "Metals",
            "email": "office@asha.example",
            "bank": "370400440",
        }
        for field, value in (details | {"account": account}).items():
            service.fill(f"#{field}", value)
        service.get_by_role("button", name="Submit").click()
        yes = page.get_by_role("button", name="Yes, send it")
        yes.wait_for()
        check("before the yes the supplier sees what arrives", "arrives at your bank" in page.inner_text("main"))
        check("and nothing has left the wallet", asha.balance() == 8 * UNIT)
        start = time.time()
        yes.click()
        page.get_by_text("is paid out to your bank account").wait_for()
        says = page.get_by_text("is paid out to your bank account").inner_text()
        check(
            "the service says that it paid",
            asha.balance() == 0,
            f"{says}, {time.time() - start:.0f} seconds after the yes",
        )
        check("our page and server never got the bank account", not any(account in one for one in browser.sent))
    finally:
        browser.close()


def main():
    if sys.argv[3:] == ["bank"]:
        with tempfile.TemporaryDirectory(dir=sys.argv[2]) as folder:
            to_the_bank(folder)
        return not all(ok for ok, _ in rows)
    with tempfile.TemporaryDirectory(dir=sys.argv[2]) as folder:
        office = Office(folder)
        print("contract", office.ledger.state["contract"], flush=True)
        browser = Browser(sys.argv[1])
        print("browser", browser.version, flush=True)
        shop = Keypair.random()  # somewhere to send money
        people = office.people
        people.service.sending.send_and_wait(
            people.service.ledger.add_signature(
                op := office.ledger.draft("accept_token", [shop.public_key], address=shop.public_key),
                shop.public_key,
                shop.sign(hashlib.sha256(office.ledger.payload(op, shop.public_key)).digest()),
            )
        )
        try:
            asha, bo, cora, dan = (Supplier(office, browser, account) for account in NAMES)
            asha_key = sign_up_with_key(office, browser, asha, shop.public_key)
            wrong_passkey(office, browser, asha, shop.public_key)
            bo_key = sign_up_again(office, browser, bo)
            sign_up_without_backup(office, browser, cora)
            used_and_crashed(office, browser, asha, dan)
            saved = Path(folder) / "saved-recover.html"  # what the supplier saved with the backup
            fees = office.service.store.all("SELECT what, wallet, tx, stroops FROM fees ORDER BY rowid")
            print(
                "NOTE  fees in lumens:",
                *(f"{f['what']} {lumens(f['stroops'])} {f['tx'][:8]}" for f in fees),
                sep="\n  ",
                flush=True,
            )
            phone_lost(office, asha, asha_key, f"file://{saved}", shop.public_key)
            name_changed(office, asha, asha_key, bo, bo_key, f"file://{saved}", shop.public_key)
            address_change(office, cora)
            browser.page.goto(f"http://127.0.0.1:{office.port}/#/supplier")
            browser.page.wait_for_url("http://localhost:*/**")
            check("a page opened by number moves to the name localhost", True, browser.page.url)
        finally:
            browser.close()
    print("seconds", seconds)
    failed = [name for ok, name in rows if not ok]
    print(f"{len(rows) - len(failed)} of {len(rows)} passed", *failed, sep="\n  ")
    return bool(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
