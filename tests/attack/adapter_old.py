"""The two servers of the earlier round, started unedited, on Stellar testnet.

Needs OLD_SERVERS (folder with w1-test and x1-test), WORK (temp folder) and a Python
with stellar-sdk, requests and lxml. Sending a file pays it; there are no approvals.
"""
import os
import pathlib
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

import requests

from files import BOLT, STEEL
from target import Entry, Reply, Target

HORIZON = "https://horizon-testnet.stellar.org"


class Relay:
    """Passes the server's traffic to the normal proxy; closing it is a network failure."""

    def __init__(self, upstream):
        self.up, self.open, self.live = upstream, True, set()
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            a, _ = self.sock.accept()
            if not self.open:
                a.close()
                continue
            b = socket.create_connection((self.up.hostname, self.up.port))
            self.live |= {a, b}
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self.pipe, args=(x, y), daemon=True).start()

    def pipe(self, x, y):
        try:
            while data := x.recv(65536):
                y.sendall(data)
        except OSError:
            pass
        for s in (x, y):
            self.live.discard(s)
            s.close()

    def cut(self):
        self.open = False
        for s in list(self.live):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Old(Target):
    def __init__(self, name, script, port):
        self.name, self.port = name, port
        self.script = pathlib.Path(os.environ["OLD_SERVERS"]) / script
        self.dir = pathlib.Path(os.environ["WORK"]) / name
        self.dir.mkdir(parents=True, exist_ok=True)
        self.proc = None

    def start(self):
        for f in ("db", "addresses"):
            (self.dir / f).unlink(missing_ok=True)
        up = urlsplit(os.environ["HTTPS_PROXY"])
        self.relay = Relay(up)
        login = up.netloc.rpartition("@")[0]
        self.proxy = urlunsplit((up.scheme, (login + "@" if login else "") + f"127.0.0.1:{self.relay.port}", "", "", ""))
        assert self.run(), "server did not start: " + self.log()
        a = (self.dir / "addresses").read_text().split()     # order of making: issuer, company, suppliers, spare
        self.issuer, self.company, self.who = a[0], a[1], {a[2]: STEEL, a[3]: BOLT}

    def run(self):
        env = dict(os.environ, HTTPS_PROXY=self.proxy, https_proxy=self.proxy)
        self.proc = subprocess.Popen(
            [sys.executable, str(pathlib.Path(__file__).with_name("launch_old.py")), str(self.script),
             str(self.dir / "addresses"), str(self.dir / "db"), STEEL, BOLT],
            env=env, stdout=open(self.dir / "log", "w"), stderr=subprocess.STDOUT)
        for _ in range(180):
            if "ready" in self.log().split("\n"):
                return True
            if self.proc.poll() is not None:
                return False
            time.sleep(1)
        return False

    def log(self):
        return (self.dir / "log").read_text()

    def stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()

    def healthy(self):
        """A dead server gets a new start, new accounts and empty records before the next case."""
        if self.proc.poll() is None:
            return True
        self.start()
        return True

    def restart(self):
        assert self.run(), "cannot start again on its own records: " + self.log().strip().split("\n")[-1]

    def submit(self, xml):
        try:
            r = requests.post(f"http://127.0.0.1:{self.port}/", data=xml, timeout=240)
            return Reply(r.ok, r.text)
        except requests.RequestException as e:
            return Reply(False, f"no answer: {type(e).__name__}")

    def submit_and_kill(self, xml, seconds):
        threading.Thread(target=self.submit, args=(xml,), daemon=True).start()
        time.sleep(seconds)
        self.stop()

    def ledger(self):
        for wait in (1, 3, 9, 20):
            try:
                r = requests.get(f"{HORIZON}/accounts/{self.company}/payments", params={"limit": 200, "order": "desc"}, timeout=60)
                r.raise_for_status()
                break
            except requests.RequestException:
                time.sleep(wait)
        return [Entry(p["id"], p["to"], self.who.get(p["to"], "?"), Decimal(p["amount"]))
                for p in r.json()["_embedded"]["records"]
                if p["type"] == "payment" and p["from"] == self.company and p.get("asset_issuer") == self.issuer]

    def wipe(self):
        with sqlite3.connect(self.dir / "db") as db:
            db.execute("delete from line")

    def statement(self):
        r = requests.get(f"http://127.0.0.1:{self.port}/statement", timeout=240)
        return r.content if r.ok else None

    def cut_network(self):
        self.relay.cut()

    def restore_network(self):
        self.relay.open = True


targets = {"w1": lambda: Old("w1", "w1-test/bankserver.py", 4310),
           "x1": lambda: Old("x1", "x1-test/bankserver_x1.py", 4320)}
