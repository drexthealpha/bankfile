"""A customer signs once on the real payment page, on Stellar's test network: its invoice and two approved bills are paid
in that one transaction. The company has no money before. A small wallet is played here. With a FOLDER it is the real Varial
extension, which is kept there.

    server/.venv/bin/python tests/people/customer.py [FOLDER]        about 3 minutes"""

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("server", "server/tests", "tests/wallet")]
import requests
from helpers import BOLT, STEEL, People, pain
from playwright.sync_api import sync_playwright
from stellar_sdk import Asset, Keypair, TransactionBuilder
from varial import Person, download
from werkzeug.serving import make_server

from bankfile.ledger.soroban import SorobanLedger
from bankfile.ledger.testnet import FRIENDBOT, PASSPHRASE
from bankfile.service import Company, Service
from bankfile.store import Store
from bankfile.web import create_app, create_pages

PORT, REFERENCE = 4391, "RF18539007547034"
SITE = f"http://localhost:{PORT}"
# What the page gets in place of the library that talks to the wallet extension. It signs what it is given, as somebody who presses yes.
WALLET = """{
  const key = () => StellarSdk.Keypair.fromSecret("%s"), networkPassphrase = "%s"
  window.freighterApi = {
    isConnected: async () => ({ isConnected: true }),
    requestAccess: async () => ({ address: key().publicKey() }),
    getNetwork: async () => ({ networkPassphrase }),
    signTransaction: async (xdr) => {
      const asked = StellarSdk.TransactionBuilder.fromXDR(xdr, networkPassphrase)
      asked.sign(key())
      return { signedTxXdr: asked.toXDR() }
    },
  }
}"""


def expect(what, holds, detail=""):
    print(f"{'ok  ' if holds else 'FAIL'}  {what}  {detail}", flush=True)
    if not holds:
        sys.exit(1)


def give_money(ledger, who, amount, sign):
    """The customer's wallet accepts the coin and gets some. `sign` gives the wallet's own signature."""
    requests.get(FRIENDBOT, params={"addr": who}, timeout=90).raise_for_status()
    coin = Asset(*ledger.asset.split(":"))
    accepts = TransactionBuilder(ledger._account(who)[0], PASSPHRASE, 10_000).append_change_trust_op(coin)
    answer = ledger.rpc.send_transaction(
        TransactionBuilder.from_xdr(sign(accepts.set_timeout(300).build()), PASSPHRASE)
    )
    ledger.rpc.poll_transaction(answer.hash)
    issuer = ledger._key("test_token_issuer")
    ledger._confirmed(ledger._sign_plain(issuer, lambda b: b.append_payment_op(who, coin, amount)))


def small_wallet(playwright, ledger, open_page):
    """A key that signs what it is given, as somebody who presses yes."""
    key = Keypair.random()

    def sign(envelope):
        envelope.sign(key)
        return envelope.to_xdr()

    give_money(ledger, key.public_key, "1000", sign)
    proxy = os.environ.get("HTTPS_PROXY")
    chrome = playwright.chromium.launch(proxy={"server": proxy, "bypass": "localhost,127.0.0.1"} if proxy else None)
    page, wallet = chrome.new_page(), WALLET % (key.secret, PASSPHRASE)
    page.route("**/freighter-api-*.js", lambda route: route.fulfill(body=wallet, content_type="text/javascript"))
    open_page(page)
    page.get_by_role("button", name="Pay with my wallet").click()
    return page


def real_wallet(playwright, ledger, open_page, keep, folder):
    """The Varial extension as its maker gives it. Its own window asks the customer."""
    person = Person(playwright, download(keep), str(folder / "customer"))
    page = person.page
    open_page(page)
    asks = "window.said = freighterApi.%s"
    person.says_yes(lambda: page.evaluate("() => { %s }" % (asks % "requestAccess()")))
    who = page.evaluate("async () => (await window.said).address")

    def sign(envelope):
        words = json.dumps({"networkPassphrase": PASSPHRASE, "address": who})
        call = f"signTransaction({json.dumps(envelope.to_xdr())}, {words})"
        person.says_yes(lambda: page.evaluate("() => { %s }" % (asks % call)))
        return page.evaluate("async () => (await window.said).signedTxXdr")

    give_money(ledger, who, "1000", sign)
    person.says_yes(lambda: page.get_by_role("button", name="Pay with my wallet").click())
    print("      Varial asked:", person.shown[-1][:300])
    return page


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        folder = Path(folder)
        ledger = SorobanLedger(folder, ROOT / "contract/wasm/bankfile.wasm", change_wait=5, window=1, opening=0)
        company = Company("agency", "Agency", "NL91ABNA0417164300", "EUR", 200_000, os.urandom(32))
        people = People(Service(Store(folder / "db"), ledger, company, wait_seconds=75))
        service = people.service
        service.people.open_account("ben")
        for account, name in ((STEEL, "Studio Ltd"), (BOLT, "Freelancer SA")):
            service.suppliers.of_account(account, name)
            people.enrol(account)
        bills = people.pay_file(pain([(STEEL, "Studio", "500.00", "INV-7"), (BOLT, "Freelancer", "300.00", "B-8")]))
        states = people.states(bills)
        expect("two approved bills wait, and the company has nothing", states == [("batched", None)] * 2)

        for port, app in ((PORT, create_pages()), (PORT + 1, create_app(service, SITE))):
            threading.Thread(
                target=make_server("127.0.0.1", port, app, threaded=True).serve_forever, daemon=True
            ).start()

        def open_page(page):
            page.goto(f"{SITE}/#/pay?reference={REFERENCE}&amount=1000")
            page.get_by_role("button", name="Pay with my wallet").wait_for()

        wallet = (real_wallet, sys.argv[1], folder) if sys.argv[1:] else (small_wallet,)
        page = wallet[0](playwright, ledger, open_page, *wallet[1:])
        page.get_by_text("You paid 1000.00").wait_for(timeout=120_000)
        expect("the page says that two bills were paid too", "2 bills that Agency owes" in page.inner_text("main"))
        tx = page.get_by_role("link", name="See it").get_attribute("href").rsplit("/", 1)[1]
        page.context.close()

        expect("the company keeps 200.00", ledger.balance() == 200_00)
        time.sleep(6)
        service.recover()
        lines = [(line["state"], line["tx"]) for line in people.lines(bills)]
        expect("its records name the customer's own transaction for both bills", lines == [("paid", tx)] * 2, tx)
        print(json.dumps({"contract": ledger.address, "tx": tx}))


if __name__ == "__main__":
    main()
