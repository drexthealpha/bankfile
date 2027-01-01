"""A customer signs once on the real payment page, on Stellar's test network: its invoice and two approved bills are paid
in that one transaction. The company has no money before. A small wallet is played here; tests/wallet runs the real one.

    server/.venv/bin/python tests/people/customer.py        about 3 minutes"""

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "server/tests")]
import requests
from helpers import BOLT, STEEL, People, pain
from playwright.sync_api import sync_playwright
from stellar_sdk import Asset, Keypair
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


def customer_with_money(ledger, amount):
    who, coin = Keypair.random(), Asset(*ledger.asset.split(":"))
    requests.get(FRIENDBOT, params={"addr": who.public_key}, timeout=90).raise_for_status()

    def fill(b):
        return b.append_change_trust_op(coin, source=who.public_key).append_payment_op(who.public_key, coin, amount)

    ledger._confirmed(ledger._sign_plain(ledger._key("test_token_issuer"), fill, who))
    return who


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
        customer = customer_with_money(ledger, "1000")

        for port, app in ((PORT, create_pages()), (PORT + 1, create_app(service, SITE))):
            threading.Thread(
                target=make_server("127.0.0.1", port, app, threaded=True).serve_forever, daemon=True
            ).start()
        proxy = os.environ.get("HTTPS_PROXY")
        chrome = playwright.chromium.launch(proxy={"server": proxy, "bypass": "localhost,127.0.0.1"} if proxy else None)
        page = chrome.new_page()
        wallet = WALLET % (customer.secret, PASSPHRASE)
        page.route("**/freighter-api-*.js", lambda route: route.fulfill(body=wallet, content_type="text/javascript"))
        page.goto(f"{SITE}/#/pay?reference={REFERENCE}&amount=1000")
        page.get_by_role("button", name="Pay with my wallet").click()
        page.get_by_text("You paid 1000.00").wait_for(timeout=120_000)
        expect("the page says that two bills were paid too", "2 bills that Agency owes" in page.inner_text("main"))
        tx = page.get_by_role("link", name="See it").get_attribute("href").rsplit("/", 1)[1]
        chrome.close()

        expect("the company keeps 200.00", ledger.balance() == 200_00)
        time.sleep(6)
        service.recover()
        lines = [(line["state"], line["tx"]) for line in people.lines(bills)]
        expect("its records name the customer's own transaction for both bills", lines == [("paid", tx)] * 2, tx)
        print(json.dumps({"contract": ledger.address, "tx": tx}))


if __name__ == "__main__":
    main()
