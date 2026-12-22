"""The bank file server, started with its own start.sh and driven over HTTP like people do.

Targets: practice (its local test ledger) and testnet (the real contract).
Needs WORK (temp folder); testnet also needs BANKFILE_WASM. BANKFILE_SERVER may name a copy to test. BANKFILE_VENV may name an existing one.
The approvers' and suppliers' keys are made here for each run and are never printed or saved.
"""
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
import threading
import time
from decimal import Decimal
from urllib.parse import urlsplit

import requests
from stellar_sdk import Keypair, Network, SorobanServer, scval, soroban_rpc
from stellar_sdk import xdr as X
from stellar_sdk.contract import ContractClient

from adapter_old import Relay
from files import BOLT, STEEL, Line, make
from target import Entry, Missing, Reply, Target

SERVER = pathlib.Path(os.environ.get("BANKFILE_SERVER") or pathlib.Path(__file__).resolve().parents[2] / "server")
RPC = "https://soroban-testnet.stellar.org"
LOGIN = {"P": "ana", "A": "ben", "B": "carla"}      # P prepares, A and B approve
WAITING = r"<h2>Batch (\d+):[^<]*</h2>\s*<p>Needs"


class New(Target):
    limit, clean_each = "20", True

    def __init__(self, kind, port):
        self.kind, self.port, self.name = kind, port, f"{kind}-{port}"
        self.practice = kind == "practice"
        self.wait = 45 if self.practice else 90
        self.url = f"http://127.0.0.1:{port}"
        self.proc, self.relay, self.last = None, None, threading.Event()

    # ---- running it ----
    def start(self):
        self.stop()
        self.dir = pathlib.Path(os.environ["WORK"]) / f"{self.name}-{time.time_ns()}"
        self.dir.mkdir(parents=True)
        self.wallet, self.owner, self.released, self.stranger = {}, {}, [], None
        self.keys = {who: Keypair.random() for who in "ABX"}
        if not self.practice and not self.relay:
            self.relay = Relay(urlsplit(os.environ["HTTPS_PROXY"]))
        self.run()
        self.sign_in()
        for who in "AB":
            self.register(who)
        for _ in range(4):      # testnet can be slow; the server says a repeated try continues where it stopped
            r = self.form("A", "/account/open")
            if r.ok or "already open" in r.text:
                break
            time.sleep(10)
        else:
            self.ok(r)
        number = self.file_of(self.send_file(make([Line(STEEL, "0.11", "SEED1"), Line(BOLT, "0.12", "SEED2")])).text)
        for iban in (STEEL, BOLT):
            r = self.link(iban)
            assert r.ok, "could not link a supplier: " + r.text[:200]
        self.reject_all(number)

    def run(self):
        env = dict(os.environ, BANKFILE_LEDGER=self.kind, BANKFILE_DATA=str(self.dir), BANKFILE_PORT=str(self.port),
                   BANKFILE_LIMIT=self.limit, BANKFILE_CHANGE_WAIT=str(self.wait))
        if self.practice:
            env["BANKFILE_TEST_PAUSE_AFTER_SEND"] = "0.4"      # leaves time to kill it between sending and recording
        else:
            env["HTTPS_PROXY"] = env["https_proxy"] = f"http://127.0.0.1:{self.relay.port}"
        with open(self.dir / "log", "w") as log:
            self.proc = subprocess.Popen(["sh", str(SERVER / "start.sh")], env=env, stdout=log,
                                         stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(480):
            time.sleep(0.25)
            assert self.proc.poll() is None, "server stopped: " + self.text()[-300:]
            try:
                requests.get(self.url + "/login", timeout=5)
                return
            except requests.RequestException:
                pass
        raise AssertionError("server did not start")

    def text(self):
        return (self.dir / "log").read_text()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait()

    def restart(self):
        self.stop()
        self.run()

    def wipe(self):
        """The database is lost; the company file with its secret and the ledger are kept."""
        self.stop()
        for f in self.dir.glob("bankfile.db*"):
            f.unlink()
        self.run()
        self.sign_in()
        for who in "AB":
            self.register(who)

    # ---- people ----
    def sign_in(self):
        words = dict(re.findall(r"^  (\w+)\s+(?:preparer|approver)\s+(\S+)$", self.text(), re.M))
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
        assert r.ok, f"{r.status_code} {re.sub(r'<[^>]+>|\s+', ' ', r.text)[:300]}"
        return r

    def sign(self, who, purpose, subject=""):
        r = self.json(who, "/sign/begin", purpose=purpose, subject=str(subject))
        if not r.ok:
            return Reply(False, r.text)
        ask = r.json()
        r = self.json(who, "/sign/finish", id=ask["id"], signature=self.sig(self.keys[who], base64.b64decode(ask["payload"])))
        return Reply(r.ok, r.text)

    # ---- files ----
    def send_file(self, xml):
        return self.http["P"].post(self.url + "/files", files={"file": ("pay.xml", xml)},
                                   data={"csrf": self.csrf["P"]}, timeout=300)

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
            time.sleep(0.3 if self.practice else 2)

    def submit_and_kill(self, xml, seconds):
        def work():
            try:
                self.submit(xml)
            except Exception:
                pass            # the server is killed under it
        self.last.clear()
        threading.Thread(target=work, daemon=True).start()
        assert self.last.wait(120), "the last approval never came"
        time.sleep(seconds)
        self.stop()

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
            if not self.practice:
                self.direct_approve(batch, "X", 3600)
            r = self.json("P", "/sign/begin", purpose="approve", subject=str(batch))   # the preparer tries
            return Reply(r.ok, r.text)
        if seconds:
            if self.practice:
                raise Missing("short approval time (fixed at 7 days)")
            return self.direct_approve(batch, who, seconds)
        return self.sign(who, "approve", batch)

    def pay(self, batch):
        """Payment starts by itself when the approvals are complete. Give it time."""
        time.sleep(1 if self.practice else 6)
        if batch:
            self.settle(self.row("SELECT file_id FROM batches WHERE id=?", batch)[0])
        return Reply(True, "")

    def row(self, sql, *args):
        with sqlite3.connect(self.dir / "bankfile.db", timeout=30) as db:
            return db.execute(sql, args).fetchone()

    def pay_altered(self, batch, amount=None, iban=None):
        """practice: the server's own records are changed. testnet: a stranger sends the changed line to the contract."""
        keys, seq, payee, cents, address = json.loads(self.row("SELECT frozen FROM batch_lines WHERE batch_id=?", batch)[0])
        cents = int(Decimal(amount) * 100) if amount else cents
        if iban:
            payee, address = self.row("SELECT payee_hash, address FROM suppliers WHERE id=?", iban)
        if self.practice:
            with sqlite3.connect(self.dir / "bankfile.db", timeout=30) as db:
                db.execute("UPDATE batch_lines SET frozen=? WHERE batch_id=?", (json.dumps([keys, seq, payee, cents, address]), batch))
            self.approve(batch, "B")
            return self.pay(batch)
        root, total, count, expires = self.row("SELECT root, total, count, expires FROM batches WHERE id=?", batch)
        self.stop()             # so that only the changed line is sent
        try:
            r = self.direct("approve", "B", scval.to_bytes(bytes.fromhex(root)), scval.to_int128(total * 10**5),
                            scval.to_uint32(count), scval.to_uint64(expires), scval.to_address(self.keys["B"].public_key))
            assert r.ok, "the second approval did not arrive, so nothing was tested: " + r.text[:200]
            line = scval.to_struct({"keys": scval.to_vec([scval.to_bytes(bytes.fromhex(k)) for k in keys]), "seq": scval.to_uint32(seq),
                                    "payee_hash": scval.to_bytes(bytes.fromhex(payee)),
                                    "amount": scval.to_int128(cents * 10**5), "proof": scval.to_vec([])})
            r = self.direct("pay", None, scval.to_bytes(bytes.fromhex(root)), scval.to_vec([line]))
            assert r.ok or "Error(Contract" in r.text, "the changed line never reached the contract: " + r.text[:200]
            return r
        finally:
            self.run()
            time.sleep(15)      # the server now pays the approved line itself; let that finish
            self.pay(batch)

    # ---- straight to the contract, without the server ----
    def direct(self, function, who, *args):
        if not self.stranger:
            self.stranger = Keypair.random()
            requests.get("https://friendbot.stellar.org", params={"addr": self.stranger.public_key}, timeout=90).raise_for_status()
        contract = json.loads((self.dir / "stellar.json").read_text())["contract"]
        client = ContractClient(contract, RPC, Network.TESTNET_NETWORK_PASSPHRASE)
        try:
            tx = client.invoke(function, list(args), source=self.stranger.public_key, signer=self.stranger)
            if who:
                tx.sign_auth_entries(self.keys[who])
            tx.sign_and_submit()
            return Reply(True, "")
        except Exception as e:
            code = re.search(r"Error\(Contract, #\d+\)", str(e))
            print(f"         contract refused {function}: {code[0] if code else type(e).__name__ + ' ' + str(e)[:120]}")
            return Reply(False, str(e))

    def direct_approve(self, batch, who, seconds):
        root, total, count = self.row("SELECT root, total, count FROM batches WHERE id=?", batch)
        r = self.direct("approve", who, scval.to_bytes(bytes.fromhex(root)), scval.to_int128(total * 10**5), scval.to_uint32(count),
                        scval.to_uint64(int(time.time()) + seconds), scval.to_address(self.keys[who].public_key))
        assert r.ok or who == "X", "the short approval did not arrive, so nothing was tested: " + r.text[:200]
        return r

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
        self.reject_all(self.file_of(self.send_file(make([Line(iban, "0.13", "HELLO")])).text))   # it appears with its first file
        return iban

    def invite(self, iban, who="A"):
        r = self.ok(self.form(who, "/suppliers/invite", supplier=iban))
        return re.search(r'id="link">[^<]*(/supplier/[^<]+)<', r.text)[1]

    def signed(self, path, ask, key):
        return self.ok(self.json(None, path + "/signed", id=ask["id"], address=ask["address"],
                                 signature=self.sig(key, base64.b64decode(ask["payload"])))).json()["result"]

    def link(self, iban, signed=True, who="A"):
        if not signed:
            return self.sign(who, "link", iban)
        key, path = Keypair.random(), self.invite(iban, who)
        for _ in range(3):
            if self.signed(path, self.ok(self.json(None, path + "/next", address=key.public_key)).json(), key) == "done":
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
                self.sign(who, "request_change", iban)       # one person asks twice
        return new.public_key

    def apply_change(self, iban):
        """The server applies it by itself when the time is over; it looks every 20 seconds."""
        time.sleep(26)
        return Reply(True, "")

    # ---- statements and the ledger itself ----
    def statement(self):
        r = self.form("P", "/statements")
        if not r.ok:
            assert "Nothing has moved" in r.text, "no statement: " + re.sub(r"<[^>]+>|\s+", " ", r.text)[-300:]
            return None
        number = max(int(n) for n in re.findall(r"/statements/(\d+)\.xml", r.text))
        return self.http["P"].get(f"{self.url}/statements/{number}.xml", timeout=60).content

    def ledger(self):
        # practice keeps one row for each invoice of a line; only the first of them stands for money
        if self.practice:
            with sqlite3.connect(self.dir / "practice-ledger.db", timeout=30) as db:
                rows = db.execute("SELECT tx || key, payee, cents FROM payment WHERE first=1").fetchall()
                now = dict(db.execute("SELECT hash, address FROM payee"))
            return [Entry(i, now[p], self.owner.get(now[p], "?"), Decimal(c) / 100) for i, p, c in rows]
        state = json.loads((self.dir / "stellar.json").read_text())
        rpc, found, cursor, start = SorobanServer(RPC), [], None, state["start_ledger"]
        flt = [soroban_rpc.EventFilter(event_type=soroban_rpc.EventFilterType.CONTRACT, contract_ids=[state["token"]],
                                       topics=[[scval.to_symbol("transfer").to_xdr(), scval.to_address(state["contract"]).to_xdr(), "*", "*"]])]
        while True:
            for wait in (1, 3, 9, 27, 0):
                try:
                    page = rpc.get_events(start_ledger=start, cursor=cursor, filters=flt, limit=1000)
                    break
                except Exception:
                    if not wait:
                        raise
                    time.sleep(wait)
            found += page.events
            start, cursor = None, page.cursor
            if len(page.events) < 1000 and int(cursor.split("-")[0]) >> 32 >= page.latest_ledger - 1:
                break
        out = []
        for e in found:
            to = scval.to_native(X.SCVal.from_xdr(e.topic[2])).address
            value = scval.to_native(X.SCVal.from_xdr(e.value))
            value = value["amount"] if isinstance(value, dict) else value
            out.append(Entry(e.id, to, self.owner.get(to, "?"), Decimal(value) / 10**7))
        return out

    def cut_network(self):
        if self.practice:
            raise Missing("network to cut")
        self.relay.cut()

    def restore_network(self):
        self.relay.open = True


PORT = int(os.environ.get("TEST_PORT", "4340"))
targets = {"practice": lambda: New("practice", PORT), "testnet": lambda: New("testnet", PORT)}
