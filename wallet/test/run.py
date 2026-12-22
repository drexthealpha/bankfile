"""End to end test on Stellar testnet. Run it with ../test.sh.

The passkey device is Chromium's virtual authenticator, on our own local pages.
It stands in for a phone; no real phone, finger or face is involved.
"""

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

from stellar_sdk import Keypair, TransactionEnvelope, scval, xdr
from stellar_sdk.auth import authorization_payload_hash, build_authorization_preimage

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import chain  # noqa: E402
from browser import Browser  # noqa: E402
from invites import Refused, Store  # noqa: E402
from sponsor import KEY_VERIFIER, PASSPHRASE, Sponsor, by_signer, call  # noqa: E402
from web import make_server  # noqa: E402

DRIVER, CHROME, BUILT, WASM, TMP = sys.argv[1:6]
NATIVE = "CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC"
UNIT = 10**7
LIMIT = 100 * UNIT  # no backup: at most this much in the wallet
rows, seconds = [], {}


def check(name, ok, detail=""):
    rows.append((bool(ok), name))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def note(name, detail):
    print(f"NOTE  {name}: {detail}", flush=True)


def refusal(work, *args):
    """The refusal's text, or None if it was allowed."""
    try:
        work(*args)
    except Refused as why:
        return str(why)


class Site:
    """The company's server. Restarting it rereads everything from disk."""

    def __init__(self, company, name, port=0, accept_change=False):
        store = Store(f"{TMP}/wallet.db")
        store.check_site(name, accept_change)
        self.sponsor = Sponsor(company["sponsor"], "Test Buyer Ltd", company["contract"], company["token"],
                               company["boss"].public_key, store, LIMIT)
        self.server = make_server(self.sponsor, Path(BUILT), port=port)
        self.port = self.server.server_address[1]
        self.url = f"http://{name}:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Supplier:
    """What a supplier does, through the real pages."""

    def __init__(self, browser, phone, company, name):
        self.browser, self.phone, self.co, self.name = browser, phone, company, name
        self.payee = os.urandom(32)
        self.wallet = None

    def press(self, button, must_work=True):
        seconds[button] = self.browser.click(button)
        status = self.browser.text("#status")
        if must_work and status.startswith("Stopped"):
            raise RuntimeError(f"{self.name} {button}: {status}")
        return status

    def open(self, url):
        self.browser.open(url)
        self.browser.wait("document.body.dataset.ready")

    def open_link(self, site, **options):
        self.code = site.sponsor.invite(self.name, self.payee, **options)
        self.open(f"{site.url}/#{self.code}")

    def passkeys(self):
        return {p["credentialId"] for p in self.browser.passkeys(self.phone)}

    def create(self):
        before = self.passkeys()
        self.press("#create")
        self.mine = self.passkeys() - before
        self.wallet = self.browser.text("#wallet")

    def lose_phone(self):
        """The one test device plays everyone's phone, and holds 3 passkeys."""
        for passkey in self.mine:
            self.browser.forget(self.phone, passkey)

    def recover(self, url, kind, value=None):
        """Opens the recovery page and presses Check."""
        self.open(url)
        self.browser.run("document.querySelector(`[value=${args[0]}]`).click()", kind)
        self.browser.type("#wallet", self.wallet)
        self.browser.type("#token", self.co["token"])
        if value:
            self.browser.type(f"#{kind}", value)
        return self.press("#check", must_work=False)

    def move(self, amount, sign_outside=None):
        self.browser.type("#to", self.co["exchange"].public_key)
        self.browser.type("#amount", str(amount))
        return self.act("#move", sign_outside)

    def act(self, button, sign_outside=None):
        """Presses a recovery button. `sign_outside` stands in for the
        supplier's own Stellar wallet app: it signs a plain transaction."""
        before = self.balance()
        status = self.press(button)
        if sign_outside:
            tx = TransactionEnvelope.from_xdr(self.browser.run("return document.querySelector('#unsigned').value"), PASSPHRASE)
            tx.sign(sign_outside)
            self.browser.type("#signed", tx.to_xdr())
            status = self.press("#send-signed")
        return before - self.balance(), status

    def balance(self):
        return chain.balance(self.co["token"], self.wallet)


RECORD = """
    window.sentBodies = [];
    const realFetch = window.fetch, realSend = XMLHttpRequest.prototype.send;
    window.fetch = async (input, init) => {
        const body = input instanceof Request ? await input.clone().text() : String(init?.body ?? '');
        sentBodies.push(String(input.url ?? input) + ' ' + body);
        return realFetch(input, init);
    };
    XMLHttpRequest.prototype.send = function (body) { sentBodies.push(String(body)); return realSend.call(this, body); };
    navigator.sendBeacon = (url, body) => { sentBodies.push(url + ' ' + body); return false; };"""

STORED = """
    const all = [JSON.stringify(localStorage), JSON.stringify(sessionStorage), document.cookie];
    for (const { name } of await indexedDB.databases()) {
        const db = await new Promise((ok) => { indexedDB.open(name).onsuccess = (e) => ok(e.target.result); });
        for (const store of db.objectStoreNames) all.push(JSON.stringify(await new Promise((ok) => {
            db.transaction(store).objectStore(store).getAll().onsuccess = (e) => ok(e.target.result); })));
        db.close();
    }
    return all.join(' ');"""


def signed_transfers(browser, sponsor, wallet, to, stranger):
    """One unsigned transfer, signed by the right passkey and by a stranger's."""
    func = call(sponsor.token, "transfer", [scval.to_address(wallet), scval.to_address(to), scval.to_int128(UNIT)])
    entry = by_signer(sponsor.simulate(func, []).results[0].auth, wallet)

    def sign(passkey):
        signed = browser.run("""
            const { kit } = window.supplierWallet;
            await kit.connectWallet();
            const real = kit.webAuthn;
            if (args[1]) kit.webAuthn = { startAuthentication: ({ optionsJSON }) => real.startAuthentication(
                { optionsJSON: { ...optionsJSON, allowCredentials: [{ id: args[1], type: 'public-key' }] } }) };
            try { return await kit.signAuthEntry(args[0], { contextRuleIds: [0] }); } finally { kit.webAuthn = real; }""",
            entry, passkey)
        if signed.startswith("ERROR"):
            raise RuntimeError(signed)
        return signed
    return func, sign(None), sign(stranger)


def sign_with_key(asked, until, wallet, rule, key, claimed):
    """Signs a wallet call with `key` while claiming to be `claimed`. Written
    apart from the page's own code, so it also checks that code."""
    entry = xdr.SorobanAuthorizationEntry.from_xdr(asked)
    payload = authorization_payload_hash(build_authorization_preimage(entry, until, PASSPHRASE))
    digest = hashlib.sha256(scval.to_struct({
        "account": scval.to_address(wallet), "context_rule_ids": scval.to_vec([scval.to_uint32(rule)]),
        "signature_payload": scval.to_bytes(payload)}).to_xdr_bytes()).digest()
    signer = scval.to_vec([scval.to_symbol("External"), scval.to_address(KEY_VERIFIER), scval.to_bytes(claimed)])
    plain = entry.credentials.address or entry.credentials.address_v2
    plain.signature_expiration_ledger = xdr.Uint32(until)
    plain.signature = scval.to_struct({
        "context_rule_ids": scval.to_vec([scval.to_uint32(rule)]),
        "signers": xdr.SCVal(xdr.SCValType.SCV_MAP, map=xdr.SCMap([
            xdr.SCMapEntry(signer, scval.to_bytes(key.sign(digest)))]))})
    return entry.to_xdr()


def force_send(sponsor, func, wrong, right):
    """Sends a wrongly signed call to the chain without a passing dry run, with
    the budget measured from the rightly signed one."""
    with sponsor._sending:
        sim = sponsor.simulate(func, [right])
        tx = sponsor.rpc.prepare_transaction(sponsor._build(func, [wrong]), sim)
        tx.sign(sponsor.key)
        sent = sponsor.rpc.send_transaction(tx)
        done = sponsor.rpc.poll_transaction(sent.hash, max_attempts=40)
    return sent.hash, done.status.name


def main():
    print("Setting up a throwaway company on testnet", flush=True)
    co = chain.make_company(WASM)
    site = Site(co, "localhost")
    print("contract", co["contract"], "token", co["token"], "sponsor", co["sponsor"].public_key, flush=True)
    browser = Browser(DRIVER, CHROME, f"{TMP}/profile", 9771)
    print("browser", browser.version, flush=True)
    try:
        phone = browser.add_device()
        asha, bo, cora, dan = (Supplier(browser, phone, co, n) for n in ("Asha Metals", "Bo Tools", "Cora Paints", "Dan Cables"))
        asha_key = sign_up_with_key(browser, site, co, asha)
        wrong_passkey(browser, site, co, asha)
        sponsor_limits(browser, site, co, asha)
        bo_key = sign_up_with_address(browser, site, co, bo)
        sign_up_without_backup(browser, site, co, cora)
        used_and_crashed(browser, site, co, asha, dan)
        saved = f"{TMP}/saved-recover.html"  # what the supplier saved at sign-up
        no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        Path(saved).write_bytes(no_proxy.open(f"{site.url}/recover.html").read())
        site = phone_lost(site, co, asha, asha_key, f"file://{saved}")
        site = name_changed(site, co, asha, asha_key, bo, bo_key, f"file://{saved}")
        address_change(site, co, cora)
        wrong_places(browser, site)
    finally:
        browser.close()
    print("seconds", json.dumps(seconds))
    failed = [name for ok, name in rows if not ok]
    print(f"{len(rows) - len(failed)} of {len(rows)} passed", *failed, sep="\n  ")
    return bool(failed)


def link(site, co, supplier):
    """The supplier's last button, then the company's approval."""
    supplier.press("#link")
    start = time.time()
    done = site.sponsor.approve_link(supplier.payee, co["boss"])
    seconds["company approves"] = round(time.time() - start, 1)
    return done, site.sponsor.linked_address(supplier.payee) == supplier.wallet


def sign_up_with_key(browser, site, co, asha):
    asha.open_link(site)
    asha.create()
    check("wallet made with a passkey", len(asha.mine) == 1 and asha.wallet[0] == "C", asha.wallet)
    browser.run(RECORD)
    browser.click("#make-key")
    secret = browser.text("#key")
    browser.type("#key-end", "WRONG1")
    slip = asha.press("#save-key", must_work=False)
    browser.type("#key-end", secret[-6:])
    asha.press("#save-key")
    raw = Keypair.from_secret(secret).raw_secret_key()
    forms = [secret, raw.hex(), xdr.Hash(raw).to_xdr().rstrip("=")]
    bodies = browser.run("return window.sentBodies")
    stored = browser.run(STORED)
    disk = b"".join(p.read_bytes() for p in Path(TMP).glob("wallet.db*")).decode("latin-1")
    page = browser.run("return document.documentElement.outerHTML")
    watched = any("/relay" in b for b in bodies)  # the recorder saw the backup being turned on
    clean = watched and not any(f in text for f in forms for text in [*bodies, stored, disk, page])
    check("recovery key shown once: not sent, not stored, gone from the page",
          clean and len(stored) > 100 and "last 6" in slip, f"{len(bodies)} requests read")
    done, linked = link(site, co, asha)
    check("passkey and approver signed the link; backup is on chain", linked and site.sponsor.has_backup(asha.wallet), done)
    paid = chain.pay_supplier(co, asha.payee, 125 * UNIT)
    check("BankFile paid the wallet 125", asha.balance() == 125 * UNIT, paid)
    asha.open(f"{site.url}/")
    asha.press("#open")
    browser.type("#to", co["exchange"].public_key)
    browser.type("#amount", "25")
    text = asha.press("#send")
    check("passkey spent 25, without the private link", asha.balance() == 100 * UNIT, text)
    return Keypair.from_secret(secret)


def wrong_passkey(browser, site, co, asha):
    stranger = browser.run("""
        const c = await navigator.credentials.create({ publicKey: { challenge: new Uint8Array(32),
          rp: { id: location.hostname, name: 'x' }, user: { id: new Uint8Array([7]), name: 'x', displayName: 'x' },
          pubKeyCredParams: [{ type: 'public-key', alg: -7 }], authenticatorSelection: { userVerification: 'required' } } });
        return c.id;""")
    func, right, wrong = signed_transfers(browser, site.sponsor, asha.wallet, co["exchange"].public_key, stranger)
    dry = refusal(site.sponsor.simulate, func, [wrong])
    before = asha.balance()
    bad_hash, bad = force_send(site.sponsor, func, wrong, right)
    kept = asha.balance() == before
    good = site.sponsor.submit(asha.wallet, "spend", func, [right])
    check("wrong passkey refused by the chain, same call with the right one accepted",
          dry and bad == "FAILED" and kept and asha.balance() == before - UNIT, f"{bad} {bad_hash}; right {good}")


def sponsor_limits(browser, site, co, asha):
    exchange = scval.to_address(co["exchange"].public_key)
    tries = [
        call(NATIVE, "transfer", [scval.to_address(asha.wallet), exchange, scval.to_int128(1)]),
        call(co["token"], "transfer", [scval.to_address(co["sponsor"].public_key), exchange, scval.to_int128(1)]),
        call(co["contract"], "pause", [scval.to_address(co["boss"].public_key)]),
    ]
    refused = [refusal(site.sponsor.relay, func.to_xdr(), []) for func in tries]
    check("sponsor refuses calls off its list", all("does not pay" in (r or "") for r in refused))
    fees = site.sponsor.store.calls(asha.wallet)
    check("company paid every fee; the wallet never held lumens", chain.balance(NATIVE, asha.wallet) == 0,
          " ".join(f"{w}={f / UNIT:.7f} {h}" for w, h, f in fees))


def sign_up_with_address(browser, site, co, bo):
    own = Keypair.random()  # stands in for a Stellar wallet the supplier already has
    chain.fund(own)
    bo.open_link(site)
    bo.create()
    browser.type("#backup-address", co["boss"].public_key)
    company = bo.press("#save-address", must_work=False)
    check("the company cannot be a signer", "must never" in company and not site.sponsor.has_backup(bo.wallet), company)
    browser.type("#backup-address", own.public_key)
    bo.press("#save-address")
    done, linked = link(site, co, bo)
    chain.pay_supplier(co, bo.payee, 50 * UNIT)
    check("backup with an existing Stellar wallet", linked and site.sponsor.has_backup(bo.wallet), done)
    note("fees, second supplier", site.sponsor.store.calls(bo.wallet))
    return own


def sign_up_without_backup(browser, site, co, cora):
    cora.open_link(site)
    cora.create()
    shown = browser.run("const r = document.querySelector('#risk'); return r.checkVisibility() ? r.innerText : ''")
    cora.press("#skip")
    link(site, co, cora)
    ask = site.sponsor.held_reason
    first = ask(cora.payee, LIMIT), ask(cora.payee, LIMIT + 1)
    chain.pay_supplier(co, cora.payee, 60 * UNIT)
    cora.lose_phone()
    second = ask(cora.payee, 40 * UNIT), ask(cora.payee, 41 * UNIT)
    check("no backup: the page says what can be lost, and pay is held above 100",
          "lose all the money" in shown and "100" in shown and first[0] is None and first[1] and second[0] is None and second[1],
          second[1])


def used_and_crashed(browser, site, co, asha, dan):
    asha_again = refusal(site.sponsor.store.invite, asha.code)
    check("a used link is refused", "has been used" in (asha_again or ""), asha_again)
    dan.open_link(site)
    # The server loses the network after sending the new wallet.
    real = site.sponsor.rpc.poll_transaction

    def fail(*args, **kwargs):
        raise OSError("test: network lost")
    site.sponsor.rpc.poll_transaction = fail
    status = dan.press("#create", must_work=False)
    site.sponsor.rpc.poll_transaction = real
    time.sleep(10)
    restarted = Sponsor(co["sponsor"], "Test Buyer Ltd", co["contract"], co["token"], co["boss"].public_key,
                        Store(f"{TMP}/wallet.db"), LIMIT)
    info = restarted.invite_info(restarted.store.invite(dan.code))
    check("crash while making a wallet: found again after a restart", info["step"] == "backup" and info["wallet"],
          f"page said: {status}; then {info['wallet']}")


def phone_lost(site, co, asha, key, saved):
    """The phone and the company's server are both gone."""
    asha.lose_phone()
    port = site.port
    site.stop()

    wrong = asha.recover(saved, "key", Keypair.random().secret)
    func = call(co["token"], "transfer", [scval.to_address(asha.wallet), scval.to_address(co["exchange"].public_key), scval.to_int128(UNIT)])
    asked = by_signer(site.sponsor.simulate(func, []).results[0].auth, asha.wallet)
    until = site.sponsor.rpc.get_latest_ledger().sequence + 100
    good, bad = (sign_with_key(asked, until, asha.wallet, 1, k, key.raw_public_key()) for k in (key, Keypair.random()))
    before = asha.balance()
    bad_hash, status = force_send(site.sponsor, func, bad, good)
    check("wrong backup refused by the page and by the chain", "cannot open" in wrong and status == "FAILED"
          and asha.balance() == before, f"{wrong} {status} {bad_hash}")

    opened = asha.recover(saved, "key", key.secret)
    if opened:
        raise RuntimeError(opened)
    asha.press("#friendbot")
    moved, text = asha.move(10)
    seconds["recover: move money"] = seconds["#move"]
    check("phone lost, server off: the recovery key alone moved money out", moved == 10 * UNIT, text)

    site = Site(co, "localhost", port)  # the server comes back
    asha.recover(f"{site.url}/recover.html", "key", key.secret)
    before = asha.passkeys()
    _, added = asha.act("#add-passkey")
    asha.mine = asha.passkeys() - before
    seconds["recover: new passkey"] = seconds["#add-passkey"]
    asha.recover(f"{site.url}/recover.html", "passkey")
    moved, text = asha.move(5)
    check("phone lost: the recovery key added a new passkey, and it spent", moved == 5 * UNIT, f"{added} {text}")
    return site


def name_changed(site, co, asha, key, bo, bo_key, saved):
    port = site.port
    site.stop()
    blocked = refusal(Site, co, "new.localhost", port)
    check("server warns before it starts under a new name", "will not work at new.localhost" in (blocked or ""), blocked)
    site = Site(co, "new.localhost", port, accept_change=True)
    old = []
    for supplier in (asha, bo):
        supplier.open(f"{site.url}/")
        old.append(supplier.press("#open", must_work=False))
    check("name changed: old passkeys do not work", (asha.mine | bo.mine) <= asha.passkeys() and all(o.startswith("Stopped") for o in old), old)

    # Asha: recovery key. Bo: an existing Stellar wallet.
    for supplier, kind, value, outside in ((asha, "key", key.secret, None), (bo, "address", bo_key.public_key, bo_key)):
        opened = supplier.recover(saved, kind, value)
        if opened:
            raise RuntimeError(opened)
        moved, text = supplier.move(10, outside)
        check(f"name changed: backup alone moved money out ({kind})", moved == 10 * UNIT, text)
        supplier.lose_phone()  # makes room for the new passkey
        supplier.recover(f"{site.url}/recover.html", kind, value)
        _, added = supplier.act("#add-passkey", outside)
        supplier.recover(f"{site.url}/recover.html", "passkey")
        moved, text = supplier.move(5)
        check(f"name changed: backup added a new passkey, and it spent ({kind})", moved == 5 * UNIT, f"{added} {text}")
    wrong = bo.recover(saved, "address", co["exchange"].public_key)
    check("wrong Stellar wallet refused", "cannot open" in wrong, wrong)
    return site


def address_change(site, co, cora):
    """Cora had no backup and lost the phone: a new wallet for later payments."""
    sponsor, old = site.sponsor, cora.wallet
    cora.open_link(site)
    cora.create()
    cora.press("#skip")
    cora.press("#change")
    new_link = refusal(sponsor.approve_link, cora.payee, co["boss"])
    direct = refusal(sponsor.simulate, sponsor._link_call(sponsor.store.confirmed_wallet(cora.payee)), [])
    hashes = [sponsor.request_change(cora.payee, co["boss"])]
    one_only = refusal(sponsor.apply_change, cora.payee)
    hashes.append(sponsor.request_change(cora.payee, co["second"]))
    early = refusal(sponsor.apply_change, cora.payee)
    still_old = sponsor.linked_address(cora.payee) == old
    time.sleep(chain.CHANGE_WAIT + 8)
    hashes.append(sponsor.apply_change(cora.payee))
    check("linked supplier: a new link is refused; two approvers and the wait change the address",
          new_link and "#7" in direct and "#12" in one_only and "#12" in early and still_old
          and sponsor.linked_address(cora.payee) == cora.wallet != old, f"{direct} {hashes}")


def wrong_places(browser, site):
    ip = subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0]
    lan = make_server(site.sponsor, Path(BUILT), host=ip)
    threading.Thread(target=lan.serve_forever, daemon=True).start()
    for name, base in {"plain IP": f"http://127.0.0.1:{site.port}", "LAN address, no HTTPS": f"http://{ip}:{lan.server_address[1]}"}.items():
        someone = Supplier(browser, None, None, "Host test")
        someone.code = site.sponsor.invite("Host test", someone.payee)
        someone.open(f"{base}/#{someone.code}")
        note(name, someone.press("#create", must_work=False))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
