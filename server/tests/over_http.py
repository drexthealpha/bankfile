"""The real server process, and people who use it over HTTP with their own keys. Nothing here looks inside the server."""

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

import requests
from helpers import sign
from stellar_sdk import Keypair

HERE = Path(__file__).resolve().parent.parent


class Server:
    """The real process, started the way start.sh starts it."""

    def __init__(self, folder, ledger):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url, self.output = f"http://127.0.0.1:{self.port}", folder / "output.txt"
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
        self.wait_for(lambda: requests.get(self.url + "/login", timeout=5).ok, 30)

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
    """One signed-in person. The key stays here, as it stays in the browser of a real approver."""

    def __init__(self, server, name, password):
        self.server, self.http, self.key = server, requests.Session(), Keypair.random()
        assert (
            "Sign out"
            in self.http.post(server.url + "/login", data={"name": name, "password": password}, timeout=30).text
        )
        self.csrf = re.search(r'data-csrf="([^"]+)"', self.get("/"))[1]

    def upload(self, data, name="run.xml"):
        return self.http.post(
            self.server.url + "/files", data={"csrf": self.csrf}, files={"file": (name, data)}, timeout=300
        )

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
        self.json(
            "/me/key",
            {
                "address": self.key.public_key,
                "signature": base64.b64encode(self.key.sign(hashlib.sha256(text).digest())).decode(),
            },
        )

    def sign(self, purpose, subject=""):
        request = self.json("/sign/begin", {"purpose": purpose, "subject": str(subject)})
        return self.json(
            "/sign/finish", {"id": request["id"], "signature": base64.b64encode(sign(self.key, request)).decode()}
        )


def enrol(server, link, key):
    """The supplier's side: no login, only the private link and the supplier's own key."""
    path = urlsplit(link).path
    assert "Never type a secret key" in requests.get(server.url + path, timeout=30).text
    result = "next"
    while result == "next":
        request = requests.post(f"{server.url}{path}/next", json={"address": key.public_key}, timeout=300).json()
        signature = base64.b64encode(sign(key, request)).decode()
        result = requests.post(
            f"{server.url}{path}/signed",
            timeout=300,
            json={"id": request["id"], "address": key.public_key, "signature": signature},
        ).json()["result"]
