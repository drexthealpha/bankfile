"""From a paid invoice to the supplier's bank, on Stellar's test network, in the real pages of the real server. The bank
service is Stellar's own test service, testanchor.stellar.org: no real money moves.

    server/.venv/bin/python tests/people/bank.py        about 5 minutes"""

import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["BANKFILE_ASSET"] = "USDC"
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / "tests/people"),
    str(ROOT / "tests/wallet"),
    str(ROOT / "server"),
    str(ROOT / "server/tests"),
]
import requests
from approvers import HOW, SITE, check, on, person, press, rows, sign_in, start
from helpers import STEEL, pain
from playwright.sync_api import TimeoutError, sync_playwright
from stellar_sdk import Asset, Keypair, SorobanServer, TransactionBuilder, scval

from bankfile.ledger.testnet import BASE_FEE, CIRCLE, FRIENDBOT, PASSPHRASE, RPC

COIN = Asset(*CIRCLE["USDC"].split(":"))
DETAILS = {
    "amount": "6",
    "name": "Steel",
    "surname": "Office",
    "email": "office@steel.example",
    "bank": "370400440",
    "account": "DE89370400440532013000",
}


def buy_coins(contract, amount):
    """The company buys its coins on Stellar's own exchange, with test lumens."""
    buyer, network = Keypair.random(), SorobanServer(RPC)
    requests.get(FRIENDBOT, params={"addr": buyer.public_key}, timeout=90).raise_for_status()

    def send(build, prepare=False):
        builder = TransactionBuilder(network.load_account(buyer.public_key), PASSPHRASE, BASE_FEE).set_timeout(60)
        build(builder)
        tx = network.prepare_transaction(builder.build()) if prepare else builder.build()
        tx.sign(buyer)
        network.poll_transaction(network.send_transaction(tx).hash, max_attempts=40)

    send(
        lambda b: b.append_change_trust_op(COIN).append_path_payment_strict_receive_op(
            buyer.public_key, Asset.native(), "2000", COIN, str(amount), []
        )
    )
    words = [scval.to_address(buyer.public_key), scval.to_address(contract), scval.to_int128(amount * 10**7)]
    token = COIN.contract_id(PASSPHRASE)
    send(lambda b: b.append_invoke_contract_function_op(token, "transfer", words), prepare=True)


def play(chrome, words, folder):
    ana, dora, ben, carla, steel = (person(chrome) for _ in range(5))
    for name, page in {"ana": ana, "dora": dora, "ben": ben, "carla": carla}.items():
        sign_in(page, name, words[name])
    for page in (ben, carla):
        press(page, HOW)
        page.get_by_text("How do you approve?").wait_for(state="detached")
    ben.reload()
    ben.wait_for_selector("text=Open the account")
    press(ben, "Open the account")
    ben.wait_for_selector("text=Nothing to approve", timeout=300_000)
    buy_coins(json.loads((Path(folder) / "stellar.json").read_text())["contract"], 14)

    dora.goto(f"{SITE}/#/orders")
    dora.reload()
    for field, said in {"supplier": "Steel Ltd", "amount": "2000", "contact": "office@steel.example"}.items():
        dora.fill(f"#{field}", said)
    press(dora, "Save the order")
    dora.wait_for_selector("text=Your orders")
    file = Path(folder) / "week.xml"
    file.write_bytes(pain([(STEEL, "Steel Ltd", "7.00", "INV-7", "USD")]))
    ana.goto(f"{SITE}/#/home")
    ana.reload()
    ana.set_input_files("[name=file]", file)
    ana.wait_for_selector("text=We have never paid this account")
    dora.reload()
    press(dora, "Yes, this order")
    link = dora.locator("#link").inner_text()
    steel.goto(link)
    press(steel, "Make a wallet with a key")
    steel.fill("#end", steel.locator("text=/^S[A-Z2-7]{55}$/").inner_text()[-6:])
    press(steel, "I kept it. Pay me here")
    steel.wait_for_selector("text=Done. You are paid at your own wallet")
    on(ben, "approve", "INV-7")
    press(ben, "Approve")
    ana.wait_for_selector("text=See it on the ledger")
    paid = ana.locator("a[href*='/tx/']").first.get_attribute("href")
    check("the company pays the invoice with 7.00 of Circle's test USDC", True, paid)

    to_bank(steel, "6")
    down_the_chain(chrome, folder, ana, ben, carla, steel)


def down_the_chain(chrome, folder, ana, ben, carla, steel):
    """Steel Ltd pays Ore Ltd with its next bill. Ore Ltd has no wallet: it makes one behind a link, is paid there on the
    bill's day, and sends the money to its bank too."""
    soon = datetime.now(timezone.utc) + timedelta(minutes=2.5)
    file = pain([(STEEL, "Steel Ltd", "5.00", "INV-8", "USD")], msg="W2", version="09")
    (Path(folder) / "next.xml").write_bytes(
        file.replace(b"<Dt>2026-01-02</Dt>", f"<DtTm>{soon:%Y-%m-%dT%H:%M:%SZ}</DtTm>".encode())
    )
    ana.goto(f"{SITE}/#/home")
    ana.reload()
    ana.set_input_files("[name=file]", Path(folder) / "next.xml")
    ana.wait_for_selector("text=INV-8")
    on(ben, "approve", "INV-8")
    press(ben, "Approve")
    ben.wait_for_selector("text=/You approved|Nothing to approve/")
    steel.reload()
    steel.wait_for_selector("text=5.00 USD for INV-8")  # nobody allowed Steel Ltd to pay with bills yet
    for page in (ben, carla):
        page.goto(f"{SITE}/#/home")
        page.reload()
        page.get_by_label("The most that Steel Ltd may use").fill("5.00")
        press(page, "Sign") if page is ben else press(page, "Agree")
        page.get_by_role("dialog").get_by_role("button", name="Sign", exact=True).click()
        page.get_by_role("dialog").wait_for(state="detached")
    steel.reload()
    press(steel, "My supplier has no wallet")
    ore = person(chrome)
    ore.goto(steel.locator("[data-wallet-link]").inner_text())
    press(ore, "Make a wallet with a key")
    ore.fill("#end", ore.locator("text=/^S[A-Z2-7]{55}$/").inner_text()[-6:])
    press(ore, "I kept it. Pay me here")
    ore.wait_for_selector("text=Your wallet is ready")
    steel.wait_for_selector("text=Your supplier made a wallet")
    press(steel, "Pay my own supplier with this bill")
    ore.reload()
    ore.wait_for_selector("text=5.00 USD is set aside for you")
    check("a company without a wallet made one behind a link, and money is locked for it", True)
    left = max(0, round((soon - datetime.now(timezone.utc)).total_seconds()))
    print(
        f"      Not stuck: the bill is due in {left} seconds. Then Ore Ltd is paid, and sends it to its bank.",
        flush=True,
    )
    ore.wait_for_selector("text=5.00 USD was paid to you", timeout=420_000)
    paid = ore.locator("a[href*='/tx/']").first.get_attribute("href")
    check("on the bill's day it is paid in Circle's test USDC", True, paid)
    to_bank(ore, "4")


def to_bank(steel, amount):
    sent = []
    steel.on("request", lambda asked: sent.append(f"{asked.url} {asked.post_data or ''}"))
    steel.reload()
    steel.wait_for_selector("text=Send it to my bank")
    steel.locator("#amount").fill(amount)
    with steel.context.expect_page() as other:
        press(steel, "Send to my bank")
    service = other.value
    service.set_default_timeout(120_000)
    service.wait_for_selector("#account")
    check("the service's own page asks for the bank details", "stellar.org" in service.url.split("?")[0])
    for _ in range(4):  # the service's page is empty again when "Submit" is pressed before it is ready
        for field, value in (DETAILS | {"amount": amount}).items():
            service.fill(f"#{field}", value)
        service.get_by_role("button", name="Submit").click()
        try:
            steel.wait_for_selector("text=Yes, send it", timeout=20_000)
            break
        except TimeoutError:
            print("      The service's page did not take the bank details. Typing them again.", flush=True)
    check("before the yes the supplier sees what arrives", "arrives at your bank" in steel.inner_text("main"))
    began = time.time()
    press(steel, "Yes, send it")
    done = steel.get_by_text("is paid out to your bank account")
    done.wait_for()
    check(
        "the service says that it paid", True, f"{done.inner_text()}, {time.time() - began:.0f} seconds after the yes"
    )
    check("our page and server never got the bank account", not any(DETAILS["account"] in one for one in sent))


def main():
    print(
        "About 5 minutes. The first line comes after about 1: a new contract is made on the test network.", flush=True
    )
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        server, words = start(folder)
        proxy = os.environ.get("HTTPS_PROXY")
        chrome = playwright.chromium.launch(proxy={"server": proxy, "bypass": "localhost,127.0.0.1"} if proxy else None)
        try:
            play(chrome, words, folder)
        except Exception:
            for page in (page for context in chrome.contexts for page in context.pages):
                print("----", page.url.split("?")[0].split("#")[0], page.inner_text("body")[-900:], sep="\n")
            raise
        finally:
            server.terminate()
    print(f"{sum(rows)} of {len(rows)} passed")
    return sum(rows) != len(rows)


if __name__ == "__main__":
    sys.exit(main())
