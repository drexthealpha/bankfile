"""End to end on Stellar testnet: the real server, the real contract, the real pages. Run it with ../test.sh.

The passkey device is Chromium's virtual authenticator. It stands in for a phone."""

import hashlib
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from stellar_sdk import InvokeHostFunction, Keypair, TransactionBuilder, TransactionEnvelope, scval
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
from bankfile.ledger.testnet import BASE_FEE, PASSPHRASE, lumens
from bankfile.service import Company, Problem, Service
from bankfile.store import Store
from bankfile.web import create_app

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
    """The company: three people, the contract, and the web server at one name. Starting again rereads everything from disk."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.start("localhost")
        self.people = People(self.service)
        self.service.open_account("ben")
        for account, name in NAMES.items():
            self.service._supplier_of(account, name)

    def start(self, name, port=9771):
        self.service = Service(
            Store(self.folder / "db"),
            SorobanLedger(self.folder, WASM, change_wait=CHANGE_WAIT),
            Company("c1", "Test Buyer", OWN, "EUR", 10**7, b"s" * 32),
            75,
        )
        self.ledger, self.wallets = self.service.ledger, self.service.wallets
        check_name(self.service.store, f"http://{name}")
        if hasattr(self, "people"):
            self.people.service = self.service
        self.web = create_server(create_app(self.service), host="127.0.0.1", port=port, threads=8)
        self.port, self.url = self.web.effective_port, f"http://{name}:{self.web.effective_port}"
        threading.Thread(target=self.web.run, daemon=True).start()

    def stop(self):
        self.web.close()
        time.sleep(2)  # its thread lets go of the port only when it next looks up

    def pay(self, supplier, amount):
        """One line through the whole server. Returns its state afterwards."""
        self.count = getattr(self, "count", 0) + 1
        file_id = self.service.upload(
            "ana",
            "f.xml",
            pain([(supplier.id, supplier.name, f"{amount}.00", f"INV-{self.count}")], msg=f"M{self.count}"),
        )
        if self.people.states(file_id) == [("ready", None)]:
            self.people.signs("ben", "approve", self.service.make_batch("ana", file_id))
        return self.people.lines(file_id)[0]

    def linked(self, supplier):
        return self.ledger.payee(bytes.fromhex(self.service._supplier(supplier.id)["payee_hash"]))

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
        self.token = self.office.service.invite(self.office.people.user("carla"), self.id)
        page = f"{self.office.url}/supplier/{self.token}"
        self.browser.page.goto(page)
        target = self.browser.page.get_attribute("text=Use my fingerprint or face (no app needed)", "href")
        self.open(self.office.url + target)

    def create(self, must_work=True):
        before = self.browser.passkeys().keys()
        self.press("#create", must_work)
        self.mine = self.browser.passkeys().keys() - before
        self.wallet = self.browser.text("#wallet")

    def link(self):
        self.press("#link")
        start = time.time()
        tx = self.office.people.signs("carla", "link", self.id)
        seconds.setdefault("company approves", round(time.time() - start, 1))
        return tx if self.office.linked(self) == self.wallet else ""

    def recover(self, url, kind, value=None, must_work=True):
        self.open(url)
        self.browser.page.click(f"[value={kind}]")
        self.browser.type("#wallet", self.wallet)
        self.browser.type("#token", self.office.ledger.state["token"])
        if value:
            self.browser.type(f"#{kind}", value)
        return self.press("#check", must_work)

    def move(self, to, amount, outside=None):
        self.browser.type("#to", to)
        self.browser.type("#amount", str(amount))
        return self.act("#move", outside)

    def act(self, button, outside=None):
        """A recovery button. `outside` stands in for the supplier's own wallet app: it signs a plain transaction."""
        before, held = self.balance(), self.browser.passkeys().keys()
        status = self.press(button)
        self.mine = self.mine | (self.browser.passkeys().keys() - held)
        if outside:
            tx = TransactionEnvelope.from_xdr(self.browser.page.input_value("#unsigned"), PASSPHRASE)
            tx.sign(outside)
            self.browser.type("#signed", tx.to_xdr())
            status = self.press("#send-signed")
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
    browser.sent.clear()
    browser.page.click("#make-key")
    secret = browser.text("#key")
    browser.type("#key-end", "WRONG1")
    slip = asha.press("#save-key", must_work=False)
    browser.type("#key-end", secret[-6:])
    asha.press("#save-key")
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
    check(
        "passkey and approver signed the link; backup is on chain",
        tx := asha.link() if office.ledger.has_backup(asha.wallet) else "",
        tx,
    )
    paid = office.pay(asha, 125)
    check("the server paid the wallet 125, above the limit without a backup", asha.balance() == 125 * UNIT, paid["tx"])
    asha.open(f"{office.url}/wallet/")
    asha.press("#open")
    browser.type("#to", shop)
    browser.type("#amount", "25")
    text = asha.press("#send")
    check("passkey spent 25, without the private link", asha.balance() == 100 * UNIT, text)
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


def sign_up_with_address(office, browser, bo):
    own = Keypair.random()  # stands in for a Stellar wallet the supplier already has
    office.ledger._fund(own.public_key)
    bo.open_link()
    bo.create()
    browser.type("#backup-address", office.people.keys["ben"].public_key)
    company = bo.press("#save-address", must_work=False)
    check(
        "the company cannot be a signer", "must never" in company and not office.ledger.has_backup(bo.wallet), company
    )
    browser.type("#backup-address", own.public_key)
    bo.press("#save-address")
    tx = bo.link()
    office.pay(bo, 50)
    check(
        "backup with an existing Stellar wallet",
        tx and office.ledger.has_backup(bo.wallet) and bo.balance() == 50 * UNIT,
        tx,
    )
    return own


def sign_up_without_backup(office, browser, cora):
    cora.open_link()
    cora.create()
    shown = browser.page.inner_text("#risk")
    cora.press("#skip")
    cora.link()
    paid, held = office.pay(cora, 60), office.pay(cora, 41)
    check(
        "no backup: the page says what can be lost, 60 is paid, 41 more is held",
        "lose all the money" in shown
        and "100.00" in shown
        and (paid["state"], held["state"], held["hold"]) == ("paid", "held", "backup")
        and cora.balance() == 60 * UNIT,
        held["reason"],
    )
    cora.open(f"{office.url}/wallet/")
    cora.press("#open")
    browser.page.click("#add-backup")
    browser.page.click("#make-key")
    browser.type("#key-end", browser.text("#key")[-6:])
    cora.press("#save-key")
    office.service.check_lines()
    line = office.service.store.one("SELECT * FROM lines WHERE id=?", held["id"])
    check("the backup is added later, and the held line becomes ready by itself", line["state"] == "ready")


def used_and_crashed(office, browser, asha, dan):
    check("a used link says so", "has been used" in refusal(office.wallets.for_invite, asha.token))
    dan.open_link()
    real = office.ledger.outcome  # the server loses the network after sending the new wallet

    def lost(prepared):
        raise OSError("test: network lost")

    office.ledger.outcome = lost
    dan.create(must_work=False)
    status = browser.text("#status")
    office.ledger.outcome = real
    time.sleep(10)
    port = office.port
    office.stop()
    office.start("localhost", port)
    info = office.wallets.for_invite(dan.token)
    check(
        "crash while making a wallet: found again after a restart",
        info["step"] == "backup" and info["wallet"],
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
    asha.press("#friendbot")
    moved, text = asha.move(shop, 10)
    check("phone lost, server off: the recovery key alone moved money out", moved == 10 * UNIT, text)
    office.start("localhost", port)
    asha.recover(f"{office.url}/wallet/recover.html", "key", key.secret)
    _, added = asha.act("#add-passkey")
    asha.recover(f"{office.url}/wallet/recover.html", "passkey")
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
        supplier.open(f"{office.url}/wallet/")
        old.append(supplier.press("#open", must_work=False))
    check("name changed: old passkeys do not work", all(o.startswith("Stopped") for o in old), old)
    for supplier, kind, value, outside in ((asha, "key", key.secret, None), (bo, "address", bo_key.public_key, bo_key)):
        supplier.recover(saved, kind, value)
        moved, text = supplier.move(shop, 10, outside)
        check(f"name changed: backup alone moved money out ({kind})", moved == 10 * UNIT, text)
        supplier.mine = set()
        supplier.recover(f"{office.url}/wallet/recover.html", kind, value)
        _, added = supplier.act("#add-passkey", outside)
        supplier.recover(f"{office.url}/wallet/recover.html", "passkey")
        moved, text = supplier.move(shop, 5)
        check(f"name changed: backup added a new passkey, and it spent ({kind})", moved == 5 * UNIT, f"{added} {text}")


def address_change(office, cora):
    """Cora lost the phone: a new wallet for later payments."""
    old, people = cora.wallet, office.people
    cora.mine = set()
    cora.open_link()
    cora.create()
    cora.press("#skip")
    cora.press("#change")
    first = people.signs("ben", "request_change", cora.id)
    office.service.finish_changes()
    waiting = office.linked(cora)
    second = people.signs("carla", "request_change", cora.id)
    office.service.finish_changes()
    still = office.linked(cora)
    time.sleep(CHANGE_WAIT + 8)
    office.service.finish_changes()
    check(
        "linked supplier: only two approvers and the wait change the address",
        waiting == still == old and office.linked(cora) == cora.wallet != old,
        f"{first} {second}",
    )


def main():
    with tempfile.TemporaryDirectory(dir=sys.argv[2]) as folder:
        office = Office(folder)
        print("contract", office.ledger.state["contract"], flush=True)
        browser = Browser(sys.argv[1])
        print("browser", browser.version, flush=True)
        shop = Keypair.random()  # somewhere to send money
        people = office.people
        people.service._send_and_wait(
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
            bo_key = sign_up_with_address(office, browser, bo)
            sign_up_without_backup(office, browser, cora)
            used_and_crashed(office, browser, asha, dan)
            saved = Path(folder) / "saved-recover.html"  # what the supplier saved at sign-up
            saved.write_text(browser.run("return (await fetch('/wallet/recover.html')).text()"))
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
            browser.page.goto(f"http://127.0.0.1:{office.port}/wallet/")
            check(
                "a page opened by number moves to the name localhost",
                browser.page.url == f"http://localhost:{office.port}/wallet/",
                browser.page.url,
            )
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
