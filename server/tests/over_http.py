"""The real server process, and people who ask it what the pages ask, with their own keys. Nothing here looks inside."""

import base64
import hashlib
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import requests
from helpers import sign
from stellar_sdk import Keypair

from bankfile.ledger.merkle import code_message

HERE = Path(__file__).resolve().parent.parent


class Server:
    """The real process, started the way start.sh starts it."""

    def __init__(self, folder, ledger):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.pages = f"http://127.0.0.1:{self.port}"
        self.url, self.output = f"http://127.0.0.1:{self.port + 1}", folder / "output.txt"
        self.environment = {
            **os.environ,
            "BANKFILE_DATA": str(folder / "data"),
            "BANKFILE_LEDGER": ledger,
            "BANKFILE_PORT": str(self.port),
            "PYTHONUNBUFFERED": "1",
            "BANKFILE_CHANGE_WAIT": "5",
        }

    def start(self, **extra):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "bankfile"],
            cwd=HERE,
            env=self.environment | extra,
            stdout=open(self.output, "a"),
            stderr=subprocess.STDOUT,
        )
        self.wait_for(lambda: requests.get(self.url + "/api/about", timeout=5).ok, 30)

    def kill(self):
        self.process.send_signal(signal.SIGKILL)
        self.process.wait()

    def passwords(self):
        """{name: password}, printed once at the first start."""
        return dict(re.findall(r"^  (\w+) +\w+ +(\S+)$", self.output.read_text(), re.M))

    @staticmethod
    def wait_for(check, seconds):
        end = time.time() + seconds
        while True:
            try:
                if result := check():
                    return result
            except requests.ConnectionError:
                pass
            assert time.time() < end, "waited too long"
            time.sleep(0.5)


class Browser:
    """One signed-in person. The keys stay here, as they stay in the wallet and in the page of a real person."""

    def __init__(self, server, name, password):
        self.server, self.key, self.page = server, Keypair.random(), Keypair.random()
        self.http = requests.Session()
        token = self.post("login", name=name, password=password)["token"]
        self.http.headers["Authorization"] = f"Bearer {token}"
        self.me = self.get("home")["me"]
        self.approves = self.me["role"] == "approver"

    def ask(self, method, path, **more):
        return self.http.request(method, f"{self.server.url}/api/{path}", timeout=300, **more)

    def get(self, path):
        answer = self.ask("GET", path)
        assert answer.ok, answer.text
        return answer.json() if answer.headers["Content-Type"] == "application/json" else answer.content

    def post(self, path, **body):
        answer = self.ask("POST", path, json=body)
        assert answer.ok, answer.text
        return answer.json()

    def upload(self, data, name="run.xml"):
        answer = self.ask("POST", "files", files={"file": (name, data)})
        assert answer.ok, answer.text
        return answer.json()["id"]

    def make_key(self):
        """The page makes its key, and an approver connects a wallet."""
        by_page = signed(self.page, self.me["page_words"].encode())
        wallet = self.key.public_key if self.approves else ""
        self.post("key", page=self.page.public_key, page_signature=by_page, address=wallet)

    def sign(self, purpose, subject=""):
        request = self.post("sign/begin", purpose=purpose, subject=str(subject))
        by_page = base64.b64encode(sign(self.page, {"payload": request["page_payload"]})).decode()
        own = base64.b64encode(sign(self.key, request)).decode() if self.approves else by_page
        return self.post("sign/finish", id=request["id"], signature=own, page_signature=by_page)

    def orders(self, supplier="Steel Ltd", amount="5000.00", contact="office@steel.example"):
        return self.post("orders", supplier=supplier, amount=amount, contact=contact)["id"]

    def sends_link(self, account, supplier="Steel Ltd", amount="5000.00", contact="", order=None, wrote=None):
        """Says who ordered. `order`: written down earlier. `wrote`: what a test does with a new one, such as making it
        older."""
        order = order or self.orders(supplier, amount, contact or f"{account.lower()}@supplier.example")
        code = Keypair.random()
        if wrote:
            wrote(order)
        self.sign("vouch", f"{order}|{account}|{code.raw_public_key().hex()}")
        return self.post(f"orders/{order}/link", account=account)["token"], code


def signed(key, data):
    return base64.b64encode(key.sign(hashlib.sha256(data).digest())).decode()


def enrol(server, token, code, key, lost=False, old=None):
    """The supplier's side: no sign-in, only the private link with its code, and the supplier's own key. A supplier who is
    paid already signs with the `old` wallet too, or says that it is `lost`."""
    page = f"{server.url}/api/supplier/{token}"
    about = requests.get(page, timeout=30).json()
    said = code.sign(code_message(about["address"], bytes.fromhex(about["payee"]), key.public_key))
    asked = {"address": key.public_key, "code": base64.b64encode(said).decode(), "lost": lost}
    result = "next"
    while result == "next":
        request = requests.post(f"{page}/next", json=asked, timeout=300)
        assert request.ok, request.text
        request = request.json()
        signer = key if request["address"] == key.public_key else old
        answer = {"id": request["id"], "signature": base64.b64encode(sign(signer, request)).decode()}
        answer = requests.post(f"{page}/signed", json=answer | {"address": signer.public_key}, timeout=300)
        assert answer.ok, answer.text
        result = answer.json()["result"]
