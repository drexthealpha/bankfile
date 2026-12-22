"""The bank file server, started with its own start.sh and driven over HTTP the way people drive it, on its practice ledger.

BANKFILE_SERVER may name a copy to test, BANKFILE_VENV an installed environment, TEST_PORT a port. The approvers' and
suppliers' keys are made for each run and never printed or saved."""

import base64
import hashlib
import json
import os
import pathlib
import re
import secrets
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
from decimal import Decimal

import requests
from payment_files import BOLT, STEEL, Line, make
from stellar_sdk import Keypair
from target import Entry, Missing, Reply, Target

SERVER = pathlib.Path(os.environ.get("BANKFILE_SERVER") or pathlib.Path(__file__).resolve().parents[2] / "server")
LOGIN = {"P": "ana", "A": "ben", "B": "carla"}  # P prepares, A and B approve
WAITING = r"<h2>Batch (\d+):[^<]*</h2>\s*<p>Needs"


def plain_text(page):
    return re.sub(r"<[^>]+>|\s+", " ", page)


class Practice(Target):
    limit = "20"
    kind, wait = "practice", 45
    look_again = 0.3  # seconds between two looks at a page
    settling = 1  # seconds until a payment has started

    def __init__(self):
        self.port = int(os.environ.get("TEST_PORT", "4340"))
        self.url = f"http://127.0.0.1:{self.port}"
        self.proc, self.last, self.work = (
            None,
            threading.Event(),
            tempfile.TemporaryDirectory(prefix="bankfile-attack-"),
        )

    # ---- running it ----
    def start(self):
        """A new company with two approvers and two linked suppliers."""
        self.halt()
        self.dir = pathlib.Path(tempfile.mkdtemp(dir=self.work.name))
        self.wallet, self.owner, self.released = {}, {}, []
        self.keys = {who: Keypair.random() for who in "ABX"}
        self.run()
        self.sign_in()
        for who in "AB":
            self.register(who)
        self.open_account()
        number = self.file_of(self.send_file(make([Line(STEEL, "0.11", "SEED1"), Line(BOLT, "0.12", "SEED2")])).text)
        for iban in (STEEL, BOLT):
            r = self.link(iban)
            assert r.ok, "could not link a supplier: " + r.text[:200]
        self.reject_all(number)

    def open_account(self):
        self.ok(self.form("A", "/account/open"))

    def settings(self):
        """BANKFILE_TEST_PAUSE_AFTER_SEND leaves time to kill the server between sending and recording."""
        return {"BANKFILE_TEST_PAUSE_AFTER_SEND": "0.4"}

    def run(self):
        env = dict(
            os.environ,
            BANKFILE_LEDGER=self.kind,
            BANKFILE_DATA=str(self.dir),
            BANKFILE_PORT=str(self.port),
            BANKFILE_LIMIT=self.limit,
            BANKFILE_CHANGE_WAIT=str(self.wait),
            **self.settings(),
        )
        with open(self.dir / "log", "w") as log:
            self.proc = subprocess.Popen(
                ["sh", str(SERVER / "start.sh")], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
            )
        for _ in range(480):
            time.sleep(0.25)
            assert self.proc.poll() is None, "server stopped: " + self.log()[-300:]
            try:
                requests.get(self.url + "/login", timeout=5)
                return
            except requests.RequestException:
                pass
        raise AssertionError("server did not start")

    def log(self):
        return (self.dir / "log").read_text()

    def halt(self):
        """kill -9, as in a crash."""
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait()

    def stop(self):
        self.halt()
        self.work.cleanup()

    def restart(self):
        self.halt()
        self.run()

    def wipe(self):
        """The database is lost; the company file with its secret and the ledger are kept."""
        self.halt()
        for f in self.dir.glob("bankfile.db*"):
            f.unlink()
        self.run()
        self.sign_in()
        for who in "AB":
            self.register(who)

    # ---- people ----
    def sign_in(self):
        words = dict(re.findall(r"^  (\w+)\s+(?:preparer|approver)\s+(\S+)$", self.log(), re.M))
        self.http, self.csrf = {}, {}
        for who, name in LOGIN.items():
            s = self.http[who] = requests.Session()
            r = s.post(self.url + "/login", data={"name": name, "password": words[name]}, timeout=60)
            self.csrf[who] = re.search(r'data-csrf="([^"]+)"', r.text)[1]

    def register(self, who):
        k = self.keys[who]
        words = f"bankfile approval key {k.public_key} {self.csrf[who]}".encode()
        r = self.json(who, "/me/key", address=k.public_key, signature=self.sig(k, words))
        assert r.ok, f"approver key refused, so nobody can approve: {r.text.strip()}"

    @staticmethod
    def sig(key, payload):
        return base64.b64encode(key.sign(hashlib.sha256(payload).digest())).decode()

    def json(self, who, path, **body):
        s = self.http[who] if who else requests
        return s.post(self.url + path, json=body, headers={"X-Csrf": self.csrf.get(who, "")}, timeout=300)

    def form(self, who, path, **body):
        return self.http[who].post(self.url + path, data=dict(body, csrf=self.csrf[who]), timeout=300)

    @staticmethod
    def ok(r):
        assert r.ok, f"{r.status_code} {plain_text(r.text)[:300]}"
        return r

    def sign(self, who, purpose, subject=""):
        r = self.json(who, "/sign/begin", purpose=purpose, subject=str(subject))
        if not r.ok:
            return Reply(False, r.text)
        ask = r.json()
        r = self.json(
            who, "/sign/finish", id=ask["id"], signature=self.sig(self.keys[who], base64.b64decode(ask["payload"]))
        )
        return Reply(r.ok, r.text)

    # ---- files ----
    def send_file(self, xml):
        return self.http["P"].post(
            self.url + "/files", files={"file": ("pay.xml", xml)}, data={"csrf": self.csrf["P"]}, timeout=300
        )

    @staticmethod
    def file_of(text):
        found = re.search(r"<h1>File (\d+)", text) or re.search(r"as file (\d+)", text)
        return found and found[1]

    def page(self, number, who="A"):
        return self.http[who].get(f"{self.url}/files/{number}", timeout=300).text

    def reject_all(self, number):
        for line in re.findall(r"/lines/(\d+)/reject", self.page(number)):
            self.form("P", f"/lines/{line}/reject")

    def batches(self, number):
        """Batches of a file that wait for approval, after asking for one."""
        self.form("P", f"/files/{number}/batch")
        return re.findall(WAITING, self.page(number))

    def files_for(self, xml):
        try:
            r = self.send_file(xml)
        except requests.RequestException as e:
            return "no answer: " + type(e).__name__, []
        number = self.file_of(r.text)
        numbers = [number] if number else []
        for item in list(self.released):
            old, ref, amount = item
            if ref.encode() in xml and f">{amount}<".encode() in xml:
                self.released.remove(item)
                numbers.append(old)
        return r.text, numbers

    def upload(self, xml):
        text, numbers = self.files_for(xml)
        waiting = [b for n in numbers for b in self.batches(n)]
        return Reply(bool(waiting), text, waiting[-1] if waiting else None)

    def submit(self, xml):
        text, numbers = self.files_for(xml)
        for n in numbers:
            for b in self.batches(n):
                self.approve(b, "A")
                if b in re.findall(WAITING, self.page(n)):
                    self.last.set()
                    self.approve(b, "B")
            self.settle(n)
            text += self.page(n)
        return Reply(bool(numbers), text)

    def settle(self, number):
        for _ in range(120):
            page = self.page(number)
            if "Being paid" not in page and "is paying now" not in page:
                return
            time.sleep(self.look_again)

    def submit_and_kill(self, xml, seconds):
        def work():
            try:
                self.submit(xml)
            except Exception:
                pass  # the server is killed under it

        self.last.clear()
        threading.Thread(target=work, daemon=True).start()
        assert self.last.wait(120), "the last approval never came"
        time.sleep(seconds)
        self.halt()

    def submit_expected(self, xml):
        text, numbers = self.files_for(xml)
        page = self.page(numbers[0])
        doubt = re.search(r'action="(/lines/\d+/clear)"', page)
        if doubt:
            self.form("A", doubt[1], reason="monthly rent", expected="1")
        elif "Held" in page and 'data-sign="repeat"' not in page:
            raise Missing("marking an equal payment as expected")
        return self.submit(xml)

    # ---- approvals ----
    def approve(self, batch, who, seconds=None):
        if not batch:
            return Reply(False, "no batch")
        if who == "X":
            r = self.json("P", "/sign/begin", purpose="approve", subject=str(batch))  # the preparer tries
            return Reply(r.ok, r.text)
        reply = self.sign(who, "approve", batch)
        if seconds:
            self.on_ledger(
                "UPDATE batch SET expires=? WHERE root=?",
                int(time.time()) + seconds,
                self.row("SELECT root FROM batches WHERE id=?", batch)[0],
            )
        return reply

    def pay(self, batch):
        """Payment starts by itself when the approvals are complete. Give it time."""
        time.sleep(self.settling)
        if batch:
            self.settle(self.row("SELECT file_id FROM batches WHERE id=?", batch)[0])
        return Reply(True, "")

    def row(self, sql, *args):
        with sqlite3.connect(self.dir / "bankfile.db", timeout=30) as db:
            return db.execute(sql, args).fetchone()

    def on_ledger(self, sql, *args):
        with sqlite3.connect(self.dir / "practice-ledger.db", timeout=30) as db:
            return db.execute(sql, args).fetchall()

    def altered(self, batch, amount, iban):
        """The first line of a batch with another amount or supplier, as [keys, seq, payee, cents, address]."""
        keys, seq, payee, cents, address = json.loads(
            self.row("SELECT frozen FROM batch_lines WHERE batch_id=?", batch)[0]
        )
        if iban:
            payee, address = self.row("SELECT payee_hash, address FROM suppliers WHERE id=?", iban)
        return [keys, seq, payee, int(Decimal(amount) * 100) if amount else cents, address]

    def pay_altered(self, batch, amount=None, iban=None):
        """Someone changes the server's own records between the two approvals."""
        with sqlite3.connect(self.dir / "bankfile.db", timeout=30) as db:
            db.execute(
                "UPDATE batch_lines SET frozen=? WHERE batch_id=?",
                (json.dumps(self.altered(batch, amount, iban)), batch),
            )
        self.approve(batch, "B")
        return self.pay(batch)

    def approve_repeat(self, iban, ref, amount, who):
        number = self.file_of(self.send_file(make([Line(iban, amount, ref)])).text)
        line = re.search(r'data-sign="repeat" data-subject="(\d+)"', self.page(number))
        assert line, "the repeat is not offered for approval"
        r = self.sign(who, "repeat", line[1])
        self.released.append((number, ref, amount))
        return r

    def cancel(self, batch, who):
        return self.sign(who, "cancel", batch)

    def pause(self, who):
        return self.sign(who, "pause")

    def resume(self, who):
        return self.sign(who, "resume")

    # ---- suppliers ----
    def new_supplier(self):
        body = f"{secrets.randbelow(10**18):018d}"
        iban = f"DE{98 - int(body + '131400') % 97:02d}{body}"
        self.reject_all(
            self.file_of(self.send_file(make([Line(iban, "0.13", "HELLO")])).text)
        )  # it appears with its first file
        return iban

    def invite(self, iban, who="A"):
        r = self.ok(self.form(who, "/suppliers/invite", supplier=iban))
        return re.search(r'id="link">[^<]*(/supplier/[^<]+)<', r.text)[1]

    def signed(self, path, ask, key):
        return self.ok(
            self.json(
                None,
                path + "/signed",
                id=ask["id"],
                address=ask["address"],
                signature=self.sig(key, base64.b64decode(ask["payload"])),
            )
        ).json()["result"]

    def link(self, iban, signed=True, who="A"):
        if not signed:
            return self.sign(who, "link", iban)
        key, path = Keypair.random(), self.invite(iban, who)
        for _ in range(3):
            if (
                self.signed(path, self.ok(self.json(None, path + "/next", address=key.public_key)).json(), key)
                == "done"
            ):
                break
        self.wallet[iban], self.owner[key.public_key] = key, iban
        return self.sign(who, "link", iban)

    def request_change(self, iban, by):
        new, path = Keypair.random(), self.invite(iban)
        self.owner[new.public_key] = iban
        for _ in range(3):
            ask = self.ok(self.json(None, path + "/next", address=new.public_key)).json()
            if ask["address"] != new.public_key:
                break
            self.signed(path, ask, new)
        if by == "old":
            self.signed(path, ask, self.wallet[iban])
        else:
            self.ok(self.json(None, path + "/lost"))
            for who in by:
                self.sign(who, "request_change", iban)
                self.sign(who, "request_change", iban)  # one person asks twice
        return new.public_key

    def apply_change(self, iban):
        """The server applies it by itself when the time is over; it looks every 20 seconds."""
        time.sleep(26)
        return Reply(True, "")

    # ---- statements and the ledger ----
    def statement(self):
        r = self.form("P", "/statements")
        if not r.ok:
            assert "Nothing has moved" in r.text, "no statement: " + plain_text(r.text)[-300:]
            return None
        number = max(int(n) for n in re.findall(r"/statements/(\d+)\.xml", r.text))
        return self.http["P"].get(f"{self.url}/statements/{number}.xml", timeout=60).content

    def ledger(self):
        """A payment of several invoices has one row for each; the first of them stands for the money."""
        now = dict(self.on_ledger("SELECT hash, address FROM payee"))
        return [
            Entry(i, now[p], self.owner.get(now[p], "?"), Decimal(c) / 100)
            for i, p, c in self.on_ledger("SELECT tx || key, payee, cents FROM payment WHERE first=1")
        ]

    def cut_network(self):
        (self.dir / "practice-ledger.off").touch()

    def restore_network(self):
        (self.dir / "practice-ledger.off").unlink()
