"""Our side of the proof: the real server on Stellar testnet, the people who use it, and a customer with an ordinary wallet."""

import json
import sys
from pathlib import Path

import requests
from stellar_sdk import Asset, Keypair, Network, SorobanServer, TransactionBuilder, scval

SERVER = Path(__file__).resolve().parents[2] / "server"
sys.path[:0] = [str(SERVER), str(SERVER / "tests")]
from over_http import Browser, Server, enrol

FEE = 200_000  # stroops; only the most that a payment may cost
PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE


class Office:
    """Ana prepares, Ben and Carla approve, Dora orders and sends the suppliers their links."""

    def __init__(self, folder):
        folder.mkdir()
        self.data, self.server = folder / "data", Server(folder, "testnet")
        self.server.start()
        passwords = self.server.passwords()
        self.ana, self.ben, self.carla, self.dora = people = [
            Browser(self.server, name, passwords[name]) for name in ("ana", "ben", "carla", "dora")
        ]
        for person in people[1:]:
            person.make_key()
        self.ben.post("open")

    @property
    def pay_page(self):
        return self.server.pages + "/#/pay"

    def link(self, order, account):
        """Dora says that the bill is for her order, and the supplier signs."""
        token, code = self.dora.sends_link(account, order=order)
        enrol(self.server, token, code, Keypair.random())

    def upload(self, file):
        """What the server says against the file, if anything."""
        answer = self.ana.ask("POST", "files", files={"file": ("payments.xml", file)})
        return answer.json().get("problem", "")

    def pay(self):
        """Both approve what waits. Returns [(supplier, state, transaction)] when nothing is on its way any more."""

        def waiting():
            return [b["id"] for b in self.ana.get("files/1")["batches"] if b["state"] == "waiting"]

        for approver in (self.ben, self.carla):
            for batch in waiting():
                approver.sign("approve", batch)
        self.server.wait_for(lambda: not {"batched", "sending", "ready"} & {s for _, s, _ in self._lines()}, 300)
        return self._lines()

    def _lines(self):
        return [(line["name"], line["state"], line["tx"] or "") for line in self.ana.get("files/1")["lines"]]

    def statement(self):
        return self.ana.get(f"statements/{self.ana.post('statements')['id']}.xml")

    def stop(self):
        self.server.kill()

    # ---- the customer ----

    def customer_pays(self, reference, amount):
        """An ordinary wallet pays the address on our payment page, knowing only what the invoice says. Returns the transaction."""
        asked = {"reference": reference, "amount": amount}
        page = requests.get(f"{self.server.url}/api/pay", params=asked, timeout=60).json()
        token, wallet = Asset(*page["asset"].split(":")), Keypair.random()
        requests.get("https://friendbot.stellar.org", params={"addr": wallet.public_key}, timeout=90).raise_for_status()
        self._send(wallet, lambda tx: tx.append_change_trust_op(token))
        issuer = Keypair.from_secret(json.loads((self.data / "server-keys.json").read_text())["test_token_issuer"])
        self._send(issuer, lambda tx: tx.append_payment_op(wallet.public_key, token, amount))  # its first test money
        units = scval.to_int128(int(page["amount"].replace(".", "")) * 100_000)
        to = [scval.to_address(wallet.public_key), scval.to_address(page["address"]), units]
        contract = token.contract_id(PASSPHRASE)
        return self._send(wallet, lambda tx: tx.append_invoke_contract_function_op(contract, "transfer", to), True)

    @staticmethod
    def _send(key, build, contract=False):
        network = SorobanServer("https://soroban-testnet.stellar.org")
        tx = TransactionBuilder(network.load_account(key.public_key), PASSPHRASE, FEE)
        build(tx)
        envelope = tx.set_timeout(120).build()
        if contract:
            envelope = network.prepare_transaction(envelope)
        envelope.sign(key)
        sent = network.send_transaction(envelope).hash
        done = network.poll_transaction(sent, max_attempts=60)
        assert done.status.value == "SUCCESS", done
        return sent
