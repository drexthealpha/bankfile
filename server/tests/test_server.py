"""End to end over HTTP against the real server process, including kill -9 between sending and recording.

Runs on the practice ledger. With BANKFILE_TESTNET=1 the same test also runs on Stellar testnet (some minutes)."""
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
from urllib.parse import urlsplit

import pytest
import requests
from stellar_sdk import Keypair

from helpers import BOLT, STEEL, pain, sign
from readers import xmlsafe

HERE = Path(__file__).resolve().parent.parent
LEDGERS = ["practice"] + (["testnet"] if os.environ.get("BANKFILE_TESTNET") else [])


class Server:
    """The real process, started the way start.sh starts it."""

    def __init__(self, folder, ledger):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url, self.output = f"http://127.0.0.1:{self.port}", folder / "output.txt"
        self.environment = {**os.environ, "BANKFILE_DATA": str(folder / "data"), "BANKFILE_LEDGER": ledger,
                            "BANKFILE_PORT": str(self.port), "PYTHONUNBUFFERED": "1", "BANKFILE_CHANGE_WAIT": "5"}

    def start(self, **extra):
        self.process = subprocess.Popen([sys.executable, "-m", "bankfile"], cwd=HERE, env=self.environment | extra,
                                        stdout=open(self.output, "a"), stderr=subprocess.STDOUT)
        self.wait_for(lambda: requests.get(self.url + "/login", timeout=5).ok, 30)

    def kill(self):
        self.process.send_signal(signal.SIGKILL)
        self.process.wait()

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


@pytest.fixture
def server_for(tmp_path):
    """Makes servers and stops them at the end, also when a test fails."""
    made = []
    yield lambda ledger: made.append(Server(tmp_path, ledger)) or made[-1]
    for server in made:
        server.kill()


class Browser:
    def __init__(self, server, name, password):
        self.server, self.http, self.key = server, requests.Session(), Keypair.random()
        assert "Sign out" in self.http.post(server.url + "/login", data={"name": name, "password": password}, timeout=30).text
        self.csrf = re.search(r'data-csrf="([^"]+)"', self.get("/"))[1]

    def get(self, path):
        answer = self.http.get(self.server.url + path, timeout=120)
        assert answer.ok, answer.text
        return answer.text

    def post(self, path, **form):
        return self.http.post(self.server.url + path, data={"csrf": self.csrf, **form}, timeout=300)

    def json(self, path, body):
        answer = self.http.post(self.server.url + path, json=body, headers={"X-Csrf": self.csrf}, timeout=300)
        assert answer.ok, answer.text
        return answer.json()

    def make_key(self):
        text = f"bankfile approval key {self.key.public_key} {self.csrf}".encode()
        self.json("/me/key", {"address": self.key.public_key,
                              "signature": base64.b64encode(self.key.sign(hashlib.sha256(text).digest())).decode()})

    def sign(self, purpose, subject=""):
        request = self.json("/sign/begin", {"purpose": purpose, "subject": str(subject)})
        return self.json("/sign/finish", {"id": request["id"], "signature": base64.b64encode(sign(self.key, request)).decode()})


def enrol(server, link, key):
    """The supplier's side: no login, only the private link and the supplier's own key."""
    path = urlsplit(link).path
    assert "Never type a secret key" in requests.get(server.url + path, timeout=30).text
    result = "next"
    while result == "next":
        request = requests.post(f"{server.url}{path}/next", json={"address": key.public_key}, timeout=300).json()
        signature = base64.b64encode(sign(key, request)).decode()
        result = requests.post(f"{server.url}{path}/signed", timeout=300,
                               json={"id": request["id"], "address": key.public_key, "signature": signature}).json()["result"]


@pytest.mark.parametrize("ledger", LEDGERS)
def test_whole_loop_with_kill_between_send_and_record(tmp_path, server_for, ledger):
    server = server_for(ledger)
    server.start(BANKFILE_TEST_PAUSE_AFTER_SEND="600")
    passwords = dict(re.findall(r"^  (\w+) +\w+ +(\S+)$", server.output.read_text(), re.M))
    ana, ben, carla = (Browser(server, name, passwords[name]) for name in ("ana", "ben", "carla"))
    for approver in (ben, carla):
        approver.make_key()
    assert ben.post("/account/open").ok and "10000.00" in ana.get("/")

    # Upload: one line is ready after its supplier signs, one has no reference, one names an unknown supplier.
    rows = [(STEEL, "Steel Ltd", "1250.00", "INV-7"), (STEEL, "Steel Ltd", "20.00", ""), (BOLT, "Bolt SA", "730.50", "B88")]
    page = ana.http.post(server.url + "/files", data={"csrf": ana.csrf}, files={"file": ("run.xml", pain(rows))}, timeout=300)
    assert page.text.count('<span class="state">Held</span>') == 3
    wallet = Keypair.random()
    link = re.search(r'id="link">([^<]+)<', ben.post("/suppliers/invite", supplier=STEEL).text)[1]
    enrol(server, link, wallet)
    ben.sign("link", STEEL)
    ana.post("/files/1/batch")

    # Above the limit: two approvals. Then the server is killed after sending and before recording.
    ben.sign("approve", 1)
    carla.sign("approve", 1)
    server.wait_for(lambda: "TEST: sent, not yet recorded" in server.output.read_text(), 120)
    assert "Being paid" in ana.get("/files/1")
    server.kill()
    if ledger == "testnet":
        time.sleep(8)  # the ledger closes while the server is dead
    server.start()
    server.wait_for(lambda: '<span class="state">Paid</span>' in ana.get("/files/1"), 180)
    assert "8750.00" in ana.get("/")  # 10000.00 - 1250.00: paid once

    # The remade file with a new number pays nothing again; another restart changes nothing.
    ana.http.post(server.url + "/files", data={"csrf": ana.csrf}, files={"file": ("again.xml", pain(rows[:1], msg="M2"))}, timeout=300)
    assert "already paid once" in ana.get("/files/2")
    server.kill()
    server.start()
    assert "8750.00" in ana.get("/")

    # The statement balances and fits the official schema; so does the status report.
    ana.post("/statements")
    statement = xmlsafe.read(ana.get("/statements/1.xml").encode())
    assert xmlsafe.schema_errors(statement, "camt.053.001.02") == []
    assert [a.text for a in statement.iterfind(".//{*}Bal/{*}Amt")] == ["10000.00", "8750.00"]
    assert [e.findtext("{*}Amt") for e in statement.iterfind(".//{*}Ntry")] == ["1250.00"]
    status = xmlsafe.read(ana.get("/files/1/status.xml").encode())
    assert xmlsafe.schema_errors(status, "pain.002.001.03") == []
    assert [s.text for s in status.iterfind(".//{*}TxSts")] == ["ACSC", "PDNG", "PDNG"]
    if ledger == "testnet":  # shown with pytest -s
        print((tmp_path / "data" / "stellar.json").read_text(), [e.text for e in statement.iterfind(".//{*}AddtlNtryInf")])


def test_doors_are_closed(tmp_path, server_for):
    server = server_for("practice")
    server.start()
    passwords = dict(re.findall(r"^  (\w+) +\w+ +(\S+)$", server.output.read_text(), re.M))
    ana = Browser(server, "ana", passwords["ana"])
    assert requests.get(server.url + "/files/1", timeout=9).url.endswith("/login")
    assert ana.http.post(server.url + "/statements", timeout=9).status_code == 403  # no form token
    assert ana.post("/account/open").status_code == 403  # a preparer may not
    assert requests.get(server.url + "/supplier/wrong", timeout=9).status_code == 400
    assert "script-src 'self'" in ana.http.get(server.url + "/", timeout=9).headers["Content-Security-Policy"]
    answers = [requests.post(server.url + "/login", data={"name": "ben", "password": "x"}, timeout=9).status_code for _ in range(6)]
    assert answers == [401] * 5 + [429]
    database = (tmp_path / "data" / "bankfile.db").read_bytes()
    assert not any(p.encode() in database for p in passwords.values())
    assert (tmp_path / "data" / "company.json").stat().st_mode & 0o077 == 0
