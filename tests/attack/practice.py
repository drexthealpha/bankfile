"""The bank file server, started with its own start.sh and driven over HTTP the way people drive it, on its practice ledger.

BANKFILE_SERVER may name a copy to test, BANKFILE_VENV an installed environment, TEST_PORT a port. The approvers' and
suppliers' keys are made for each run and never printed or saved."""

import base64
import json
import os
import pathlib
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from decimal import Decimal

import requests

SERVER = pathlib.Path(os.environ.get("BANKFILE_SERVER") or pathlib.Path(__file__).resolve().parents[2] / "server")
sys.path[:0] = [str(SERVER), str(SERVER / "tests")]
from helpers import sign
from over_http import Browser, enrol
from payment_files import BOLT, STEEL, Line, make
from stellar_sdk import Keypair
from target import Entry, Missing, Reply, Target

LOGIN = {"P": "ana", "A": "ben", "B": "carla", "D": "dora"}  # P prepares, A and B approve, D orders


class Practice(Target):
    limit = "20"
    kind, wait = "practice", 45
    look_again = 0.3  # seconds between two looks at a page
    settling = 1  # seconds until a payment has started

    def __init__(self):
        self.port = int(os.environ.get("TEST_PORT", "4340"))
        self.url = f"http://127.0.0.1:{self.port + 1}"  # the pages are at the port itself
        self.proc, self.last, self.work = (
            None,
            threading.Event(),
            tempfile.TemporaryDirectory(prefix="bankfile-attack-"),
        )

    # ---- running it ----
    def start(self):
        """A new company with two approvers and two suppliers that are paid."""
        self.halt()
        self.dir = pathlib.Path(tempfile.mkdtemp(dir=self.work.name))
        self.wallet, self.owner, self.released, self.tokens = {}, {}, [], {}
        self.keys, self.links = {who: (Keypair.random(), Keypair.random()) for who in "ABPDX"}, {}
        self.run()
        self.sign_in()
        self.open_account()
        number = self.send_file(make([Line(STEEL, "0.11", "SEED1"), Line(BOLT, "0.12", "SEED2")]))[1]
        for iban in (STEEL, BOLT):
            r = self.link(iban)
            assert r.ok, "could not link a supplier: " + r.text[:200]
        self.reject_all(number)

    def open_account(self):
        self.people["A"].post("open")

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
                requests.get(self.url + "/api/about", timeout=5)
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

    # ---- people ----
    def sign_in(self):
        words = dict(re.findall(r"^  (\w+)\s+\w+\s+(\S+)$", self.log(), re.M))
        self.people = {}
        for who, name in LOGIN.items():
            person = self.people[who] = Browser(self, name, words[name])
            person.key, person.page = self.keys[who]
            person.make_key()

    def sign(self, who, purpose, subject=""):
        try:
            return Reply(True, str(self.people[who].sign(purpose, subject)))
        except AssertionError as refused:
            return Reply(False, str(refused))

    # ---- files ----
    def send_file(self, xml):
        """(what the server said, number of the file or None)."""
        answer = self.people["P"].ask("POST", "files", files={"file": ("pay.xml", xml)})
        found = answer.json().get("id") or (re.search(r"as file (\d+)", answer.text) or [0, None])[1]
        return answer.text, found and int(found)

    def page(self, number, who="A"):
        return self.people[who].get(f"files/{number}")

    def reject_all(self, number):
        for line in self.page(number)["lines"]:
            if line["state"] in ("held", "ready"):
                self.people["P"].post(f"lines/{line['id']}/reject")

    def waiting(self, number):
        return [b["id"] for b in reversed(self.page(number)["batches"]) if b["state"] == "waiting"]

    def batches(self, number):
        """Batches of a file that wait for approval, after asking for one."""
        self.people["P"].ask("POST", f"files/{number}/batch", json={})
        return self.waiting(number)

    def files_for(self, xml):
        try:
            text, number = self.send_file(xml)
        except requests.RequestException as e:
            return "no answer: " + type(e).__name__, []
        numbers = [number] if number else []
        for item in list(self.released):
            old, ref, amount = item
            if ref.encode("ascii", "xmlcharrefreplace") in xml and f">{amount}<".encode() in xml:
                self.released.remove(item)
                numbers.append(old)
        return text, numbers

    def upload(self, xml):
        text, numbers = self.files_for(xml)
        waiting = [b for n in numbers for b in self.batches(n)]
        return Reply(bool(waiting), text, waiting[-1] if waiting else None)

    def submit(self, xml):
        text, numbers = self.files_for(xml)
        for n in numbers:
            for b in self.batches(n):
                self.approve(b, "A")
                if b in self.waiting(n):
                    self.last.set()
                    self.approve(b, "B")
            self.settle(n)
            text += json.dumps(self.page(n))
        return Reply(bool(numbers), text)

    def settle(self, number):
        for _ in range(120):
            page = self.page(number)
            if not any(line["state"] == "sending" for line in page["lines"]) and not any(
                b["state"] == "approved" for b in page["batches"]
            ):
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
        line = self.page(numbers[0])["lines"][0]
        if line["hold"] == "doubt":
            self.people["A"].post(f"lines/{line['id']}/clear", reason="monthly rent")
        elif line["state"] == "held" and line["hold"] != "repeat":
            raise Missing("marking an equal payment as expected")
        return self.submit(xml)

    # ---- approvals ----
    def approve(self, batch, who, seconds=None):
        if not batch:
            return Reply(False, "no batch")
        if who == "X":
            r = self.people["P"].ask("POST", "sign/begin", json={"purpose": "approve", "subject": str(batch)})
            return Reply(r.ok, r.text)  # the preparer tried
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

    def change(self, sql, *args):
        with sqlite3.connect(self.dir / "bankfile.db", timeout=30) as db:
            db.execute(sql, args)

    def on_ledger(self, sql, *args):
        with sqlite3.connect(self.dir / "practice-ledger.db", timeout=30) as db:
            return db.execute(sql, args).fetchall()

    def altered(self, batch, amount, iban):
        """The first line of a batch with another amount or supplier, as [keys, seq, payee, cents, address, day]."""
        keys, seq, payee, cents, address, day = json.loads(
            self.row("SELECT frozen FROM batch_lines WHERE batch_id=?", batch)[0]
        )
        if iban:
            payee, address = self.row("SELECT payee_hash, address FROM suppliers WHERE id=?", iban)
        return [keys, seq, payee, int(Decimal(amount) * 100) if amount else cents, address, day]

    def pay_altered(self, batch, amount=None, iban=None):
        """Someone changes the server's own records between the two approvals."""
        changed = json.dumps(self.altered(batch, amount, iban))
        self.change("UPDATE batch_lines SET frozen=? WHERE batch_id=?", changed, batch)
        self.approve(batch, "B")
        return self.pay(batch)

    def approve_repeat(self, iban, ref, amount, who):
        number = self.send_file(make([Line(iban, amount, ref)]))[1]
        line = next((x for x in self.page(number)["lines"] if x["hold"] == "repeat"), None)
        assert line, "the repeat is not offered for approval"
        r = self.sign(who, "repeat", line["id"])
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
        self.reject_all(self.send_file(make([Line(iban, "0.13", "HELLO")]))[1])  # it appears with its first file
        return iban

    def link(self, iban, signed=True, who="A"):
        """`who` ordered from this supplier, and the supplier signs with the code in its link. Without `signed` nobody
        has the code: the server makes one up."""
        person, key = self.people[who], Keypair.random()
        if not signed:
            order = person.post("orders", supplier="Unknown", amount="99.00", contact="a@supplier.example")["id"]
            self.long_ago(order)
            person.sign("vouch", f"{order}|{iban}|{'ab' * 32}")
            token = person.post(f"orders/{order}/link", account=iban)["token"]
            return self.answer(iban, token, Keypair.random(), key)
        self.wallet[iban] = key
        self.tokens[iban], code = person.sends_link(iban, wrote=self.long_ago)
        return self.answer(iban, self.tokens[iban], code, key)

    def long_ago(self, order):
        self.change("UPDATE orders SET last_file=0 WHERE id=?", order)

    def answer(self, iban, token, code, key, **more):
        self.owner[key.public_key] = iban
        try:
            enrol(self, token, code, key, **more)
            return Reply(True, "")
        except (AssertionError, KeyError) as refused:
            return Reply(False, str(refused))

    def request_change(self, iban, by):
        new = Keypair.random()
        if by == "old":
            self.answer(iban, *self.people["D"].sends_link(iban, wrote=self.long_ago), new, old=self.wallet[iban])
        else:  # an approver alone, with a code that he made up
            code = Keypair.random()
            page = self.people[by].ask("POST", "orders/1/link", json={"account": iban})
            self.answer(iban, page.json().get("token", "none"), code, new, lost=True)
        return new.public_key

    # ---- a bill that waits for its day ----
    def bill(self, xml):
        for who in "AB":
            self.allow("9000", who, STEEL)
        batch = self.upload(xml).batch
        self.approve(batch, "A"), self.approve(batch, "B")
        return self.row("SELECT id FROM lines WHERE batch_id=?", batch)[0]

    def _supplier_signs(self, bill, by, **what):
        """On the page behind the private link, which a thief may have read too."""
        key = self.wallet[STEEL] if by == "supplier" else Keypair.random()
        page = f"{self.url}/api/supplier/{self.tokens[STEEL]}/bill"
        return self._signs(key, key.public_key, page, page + "-signed", line=bill, **what)

    @staticmethod
    def _signs(key, who, ask, answer, **what):
        asked = requests.post(ask, json=what, timeout=300)
        if not asked.ok:
            return Reply(False, asked.text)
        said = base64.b64encode(sign(key, asked.json())).decode()
        said = requests.post(answer, json={"id": asked.json()["id"], "address": who, "signature": said}, timeout=300)
        return Reply(said.ok, said.text)

    def hand_on(self, bill, iban, other, amount, by="owner"):
        """On the page that everybody sees who knows the link of that part."""
        owner, page = self.wallet[iban], f"{self.url}/api/part/{self.row('SELECT key FROM lines WHERE id=?', bill)[0]}"
        what = {"address": owner.public_key, "to": self.wallet[other].public_key, "cents": int(Decimal(amount) * 100)}
        key = owner if by == "owner" else Keypair.random()
        return self._signs(key, owner.public_key, page + "/pass", page + "/signed", **what)

    def allow(self, amount, who, iban=STEEL):
        return self.sign(who, "allow", f"{iban}|{int(Decimal(amount) * 100)}")

    def pass_on(self, bill, iban, amount=0, by="supplier"):
        return self._supplier_signs(bill, by, to=self.wallet[iban].public_key, cents=int(Decimal(amount) * 100))

    def offer(self, bill, amount, by="supplier"):
        return self._supplier_signs(bill, by, cents=int(Decimal(amount) * 100))

    def pay_early(self, bill, who, claimed=None):
        """`claimed`: somebody writes this offer into the server's own records first."""
        if claimed:
            cents = json.dumps(int(Decimal(claimed) * 100))
            self.change("INSERT OR REPLACE INTO settings VALUES(?,?)", f"offer {bill}", cents)
        return self.sign(who, "early", bill)

    def cancel_bill(self, bill):
        batch = self.row("SELECT batch_id FROM lines WHERE id=?", bill)[0]
        assert self.cancel(batch, "B").ok, "one approver could not cancel"
        return batch

    def approve_same(self, bill):
        number = self.row("SELECT file_id FROM batches WHERE id=?", self.cancel_bill(bill))[0]
        batch = self.people["P"].post(f"files/{number}/batch")["batch"]
        for who in "AB":
            assert self.approve(batch, who).ok, "the same list could not be approved again"

    def approve_again(self, bill, xml):
        batch = self.cancel_bill(bill)
        number = self.row("SELECT file_id FROM batches WHERE id=?", batch)[0]
        self.reject_all(number)
        batch = self.upload(xml).batch
        assert self.approve(batch, "B").ok, "one approver could not approve a small bill"
        return self.row("SELECT id FROM lines WHERE batch_id=?", batch)[0]

    # ---- a thief's bill, and what people do about it ----
    def ordered(self, iban, contact, first=True, who="D"):
        """A colleague says which order the bill is for. `first`: it was written down before the bill came."""
        colleague = self.people[who]
        order = colleague.post("orders", supplier="Steel Ltd", amount="99.00", contact=contact)["id"]
        if first:
            self.long_ago(order)
        code = Keypair.random()
        r = self.sign(who, "vouch", f"{order}|{iban}|{code.raw_public_key().hex()}")
        if r.ok:
            self.links[iban] = (contact, colleague.post(f"orders/{order}/link", account=iban)["token"], code)
        return Reply(r.ok, r.text, order)

    def opened(self, iban):
        """Whoever reads the contact opens the link and says where to pay. Returns that address."""
        contact, token, code = self.links[iban]
        key = Keypair.random()
        self.answer(iban, token, code, key)
        self.owner[key.public_key] = contact
        return key.public_key

    def approve_elsewhere(self, batch, who):
        """The approver signs on a page of the thief: the wallet signs, but the key of the true page is not there."""
        person = self.people[who]
        true, person.page = person.page, Keypair.random()
        try:
            return self.sign(who, "approve", batch)
        finally:
            person.page = true

    def apply_change(self, iban):
        """The server applies it by itself when the time is over; it looks every 20 seconds."""
        time.sleep(26)
        return Reply(True, "")

    # ---- statements and the ledger ----
    def statement(self):
        r = self.people["P"].ask("POST", "statements", json={})
        if not r.ok:
            assert "Nothing has moved" in r.text, "no statement: " + r.text[-300:]
            return None
        return self.people["P"].get(f"statements/{r.json()['id']}.xml")

    def ledger(self):
        """A payment of several invoices has one row for each; the first of them stands for the money."""
        sql = "SELECT tx || key, s.address, p.rest FROM payment p JOIN payee s ON s.hash=p.payee WHERE p.first=1 AND p.rest>0"
        parts = [
            (key + to, to, cents)
            for key, sent in self.on_ledger("SELECT key, sent FROM assigned WHERE first=1")
            for to, cents in json.loads(sent).items()
        ]
        return [
            Entry(i, to, self.owner.get(to, "?"), Decimal(cents) / 100)
            for i, to, cents in [*self.on_ledger(sql), *parts]
        ]

    def cut_network(self):
        (self.dir / "practice-ledger.off").touch()

    def restore_network(self):
        (self.dir / "practice-ledger.off").unlink()
