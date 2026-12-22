"""Our side of the proof: the real server on Stellar testnet, the people who use it, and a customer with an ordinary wallet."""

import json
import sqlite3
import sys
from pathlib import Path

import requests
from lxml import html
from stellar_sdk import Asset, Keypair, Network, TransactionBuilder
from stellar_sdk import Server as Horizon
from stellar_sdk.sep.stellar_uri import PayStellarUri

SERVER = Path(__file__).resolve().parents[2] / "server"
sys.path[:0] = [str(SERVER), str(SERVER / "tests")]
from over_http import Browser, Server, enrol

FEE = 200_000  # stroops; only the most that a payment may cost
PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE


class Office:
    """Ana prepares, Ben and Carla approve. Ben links the suppliers."""

    def __init__(self, folder):
        folder.mkdir()
        self.data, self.server = folder / "data", Server(folder, "testnet")
        self.server.start()
        passwords = self.server.passwords()
        self.ana, self.ben, self.carla = (
            Browser(self.server, name, passwords[name]) for name in ("ana", "ben", "carla")
        )
        for approver in (self.ben, self.carla):
            approver.make_key()
        opened = self.ben.post("/account/open")
        assert opened.ok, opened.text

    @property
    def pay_page(self):
        return self.server.url + "/pay"

    def link(self, account):
        """A supplier we know signs with its own wallet, and Ben confirms."""
        page = html.fromstring(self.ben.post("/suppliers/invite", supplier=account).text)
        enrol(self.server, page.get_element_by_id("link").text, Keypair.random())
        self.ben.sign("link", account)

    def upload(self, file):
        """The text a person sees after uploading."""
        return html.fromstring(self.ana.upload(file).text).text_content()

    def pay(self):
        """Both approve the first file. Returns [(supplier, state, transaction)] when nothing is on its way any more."""
        assert self.ana.post("/files/1/batch").ok
        for approver in (self.ben, self.carla):
            approver.sign("approve", 1)
        self.server.wait_for(lambda: "Being paid" not in (page := self.ana.get("/files/1")) and ">Paid<" in page, 300)
        return self._lines()

    def _lines(self):
        with sqlite3.connect(self.data / "bankfile.db") as db:
            return db.execute("SELECT name, state, COALESCE(tx, '') FROM lines ORDER BY number").fetchall()

    def statement(self):
        assert self.ana.post("/statements").ok
        return self.ana.get("/statements/1.xml").encode()

    def stop(self):
        self.server.kill()

    # ---- the customer ----

    def customer_pays(self, reference, amount):
        """An ordinary wallet pays from the link on our payment page, knowing only what the invoice says. Returns the transaction."""
        page = html.fromstring(
            requests.get(self.pay_page, params={"reference": reference, "amount": amount}, timeout=60).text
        )
        link = PayStellarUri.from_uri(page.xpath("//a[starts-with(@href, 'web+stellar:')]/@href")[0])
        token, wallet = Asset(link.asset_code, link.asset_issuer), Keypair.random()
        requests.get("https://friendbot.stellar.org", params={"addr": wallet.public_key}, timeout=90).raise_for_status()
        self._send(wallet, lambda tx: tx.append_change_trust_op(token))
        issuer = Keypair.from_secret(json.loads((self.data / "server-keys.json").read_text())["test_token_issuer"])
        self._send(issuer, lambda tx: tx.append_payment_op(wallet.public_key, token, amount))  # its first test money
        return self._send(wallet, lambda tx: tx.append_payment_op(link.destination, token, link.amount), link.memo)

    @staticmethod
    def _send(key, build, memo=None):
        network = Horizon("https://horizon-testnet.stellar.org")
        tx = TransactionBuilder(network.load_account(key.public_key), PASSPHRASE, FEE)
        build(tx)
        if memo:
            tx.add_text_memo(memo)
        envelope = tx.set_timeout(120).build()
        envelope.sign(key)
        return network.submit_transaction(envelope)["hash"]
