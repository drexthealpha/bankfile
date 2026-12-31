"""The guided demo: one person plays everybody on one page, with a fresh company each time.

It uses the real server, but the page says who it plays. So it is off unless asked for, runs only on this computer, and
never touches the data of a real company."""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flask import abort, g, request
from stellar_sdk import Keypair

from ..api import download
from ..core import DAY, Problem, ask_ledger
from ..ledger import PayLine

if TYPE_CHECKING:
    from sqlite3 import Row

    from flask import Flask, Response

    from ..service import Service

HERE = Path(__file__).resolve().parent
WITHOUT_NETWORK = f"To see the same screens without the network: sh {HERE.parents[1] / 'start.sh'} practice"
FILES = ("bank-file-1.xml", "bank-file-2.xml", "bank-file-small.xml")
SUPPLIER = "6200000000000000123"  # Steel Ltd in both sample files
DEMO_COIN, DEMO_OPENING = "USD", 2000_00  # a test dollar of our own, and too few of them for the later bills
CUSTOMER_REFERENCE, CUSTOMER_AMOUNT = "RF88 2026 0042", "1480.00"  # as printed on invoice 2026-0042
PEOPLE = ("ana", "ben", "carla", "dora")


def add_demo(app: Flask, service: Service, start_session: Callable, pages: str) -> Any:
    """Adds the steps of the demo to the web server."""
    store = service.store
    ledger: Any = service.ledger  # with the tricks of cheats.py, or the practice ledger's
    passed: dict[str, Any] = {}  # the bill that is passed on, and what was asked to be signed last

    def person(name: str) -> Any:
        return store.one("SELECT * FROM users WHERE name=?", name if name in PEOPLE else "ana")

    @app.before_request
    def play() -> None:
        """The demo page names the person it plays in a header."""
        if g.session and (name := request.headers.get("X-Demo-Person")):
            g.user = person(name)

    @app.post("/api/demo/start")
    def start() -> dict:
        return {"token": start_session(person("ana")["id"])}

    @app.post("/api/demo/again")
    def again() -> dict:
        """A new demo company, when the keys of this one are in another browser. The program starts itself again."""
        if not g.session:
            abort(401)
        threading.Timer(0.3, os.execve, [sys.executable, sys.orig_argv, os.environ | {"BANKFILE_OPEN": "0"}]).start()
        return {}

    @app.post("/api/demo/as/<name>")
    def play_as(name: str) -> dict:
        """Look at the normal pages as one of the people."""
        if not g.session:
            abort(401)
        store.run("UPDATE sessions SET user_id=? WHERE token=?", person(name)["id"], g.session["token"])
        return {}

    def sample(name: str) -> Any:
        """The file as the accounting system made it. The last two bills of the first are due in 60 days, the small one
        in a minute: enough for three signatures. Without a network they need no time."""
        later = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 60 * DAY)).encode()
        soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + (3 if ledger.practice else 75))).encode()
        file = (HERE / name).read_bytes().replace(b"2027-05-31", later)
        return file.replace(b"2026-12-14T10:01:00Z", soon)

    @app.get("/api/demo/files/<name>")
    def demo_file(name: str) -> Response:
        return download(sample(name), name) if name in FILES else abort(404)

    @app.get("/api/demo/state")
    def state() -> dict:
        if not g.session:
            abort(401)
        return {
            "open": ledger.is_open(),
            "begun": store.one("SELECT 1 FROM users WHERE address IS NOT NULL") is not None,
            "progress": ledger.progress,
            "contract": getattr(ledger, "state", {}).get("contract", ""),
            "files": [_file(f) for f in store.all("SELECT * FROM files ORDER BY id")],
        }

    def _file(file: Row) -> dict:
        lines = store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file["id"])
        batch = store.one("SELECT * FROM batches WHERE file_id=? ORDER BY id DESC LIMIT 1", file["id"])
        return {
            "id": file["id"],
            "name": file["filename"],
            "lines": [
                {k: line[k] for k in ("id", "name", "account", "reference", "cents", "state", "hold", "reason", "key")}
                | {"tx": ledger.explorer(line["tx"])}
                for line in lines
            ],
            "batch": batch
            and {k: batch[k] for k in ("id", "state", "total", "problem")}
            | {"approved_by": [a["who"] for a in store.all("SELECT who FROM approvals WHERE batch_id=?", batch["id"])]},
        }

    # ---- the steps that need no signature ----

    def open_account() -> dict:
        try:
            service.people.open_account("ben")
        except Problem as problem:
            raise Problem(f"{problem} {WITHOUT_NETWORK}") from problem
        return {}

    def upload() -> dict:
        name = FILES[int(request.get_json()["file"]) - 1]
        file_id = service.files.upload("ana", name, sample(name))
        service.batches.send_ready(file_id)
        return {"file": file_id}

    def customer_pays() -> dict:
        """The customer is played here. Everything after the payment is the server's normal work."""
        reference, cents, address = service.receiving.payment_request(CUSTOMER_REFERENCE, CUSTOMER_AMOUNT)
        with service.shared.one_at_a_time:
            tx = ask_ledger(ledger.play_customer, cents, address)
            locked = service.paying.lock_parts()
        return {
            "tx": ledger.explorer(tx),
            "locked": [ledger.explorer(tx) for tx in locked],
            "address": address,
            "page": f"{pages}/#/pay?reference={reference}&amount={CUSTOMER_AMOUNT}",
        }

    def small_bill() -> dict:
        """Tried again under a new number when somebody was too slow to sign before its day."""
        tried = store.one("SELECT COUNT(*) AS n FROM files WHERE filename=?", FILES[2])["n"]
        file = sample(FILES[2]).replace(b"RUN-SMALL", b"RUN-SMALL-%d" % tried)
        file_id = service.files.upload("ana", FILES[2], file.replace(b"/0511", b"/%04d" % (511 + tried)))
        if tried:  # it looks like a repeat of the first one: an approver says that it is not, as on the normal pages
            for line in store.all("SELECT id FROM lines WHERE file_id=? AND hold='doubt'", file_id):
                service.releasing.clear_doubt(person("ben"), line["id"], "The first try was not signed in time.")
        service.batches.send_ready(file_id)
        return {"file": file_id}

    def small_bill_paid() -> dict:
        """What each company got from the small bill. The server's own worker pays it when its hour comes."""
        service.signing.pay_soon(None)
        line = store.one(
            "SELECT l.* FROM lines l JOIN files f ON f.id=l.file_id WHERE f.filename=? ORDER BY l.id DESC", FILES[2]
        )
        parts = service.batches.passed_on(line["id"])
        return {
            "paid": line["state"] == "paid",
            "key": line["key"],
            "parts": [part | {"tx": ledger.explorer(part["tx"])} for part in parts],
        }

    def statement() -> dict:
        number = service.books.make_statement("ana")
        row = store.one("SELECT * FROM statements WHERE id=?", number)
        return {"opening": row["opening"], "closing": row["closing"], "file": f"/api/statements/{number}.xml"}

    # ---- trying to cheat: a server gone bad skips its own checks and asks the contract directly ----

    def _first_payment() -> tuple[bytes, PayLine, list[PayLine], str]:
        sent = store.one("SELECT * FROM sends WHERE state='done' ORDER BY id LIMIT 1") or abort(400)
        frozen = service.batches.lines(sent["batch_id"])
        root = bytes.fromhex(store.one("SELECT root FROM batches WHERE id=?", sent["batch_id"])["root"])
        return root, frozen[json.loads(sent["line_ids"])[0]], list(frozen.values()), sent["body"]

    def _in_words(refusal: Any) -> dict:
        return {"code": refusal.code, "name": refusal.name, "text": str(refusal)}

    def _refused(call: Callable, *args: Any) -> dict:
        with service.shared.one_at_a_time:
            refusal, tx = ask_ledger(call, *args)
        return {"refusal": _in_words(refusal), "tx": ledger.explorer(tx)}

    def change_amount() -> dict:
        root, line, batch_lines, sent = _first_payment()
        return _refused(ledger.try_pay, root, line, batch_lines, sent, line.cents * 10)

    def pass_on_twice() -> dict:
        """Ben approves 100.00 alone. Steel Ltd pays Truck Co with all of that bill, and then somebody else."""
        said = request.get_json()
        for address, signature in said.get("signed", {}).items():
            passed["asked"] = ask_ledger(ledger.add_signature, passed["asked"], address, base64.b64decode(signature))
        if passed and "signed" in said:
            service.sending.send_and_wait(passed["asked"])
            (root, line, lines), to = passed["bill"], str(said["to"])
            if passed["asked"]["action"] == "assign":
                return _refused(ledger.try_pass_on, *passed["bill"])
            asked = ask_ledger(
                ledger.draft_bill, "assign", [line.address], root, line, lines, address=to, cents=line.cents
            )
        else:
            ben, payee = person("ben"), bytes.fromhex(service.suppliers.get(SUPPLIER)["payee_hash"])
            line = PayLine((os.urandom(32),), 1, payee, 10_000, ask_ledger(ledger.payee, payee))
            passed["bill"] = root, _, _ = ledger.batch_root([line]), line, [line]
            sealed = {"root": root, "total": line.cents, "count": 1, "expires": int(time.time()) + 3600}
            asked = ask_ledger(ledger.draft, "approve", [ben["page"], ben["address"]], **sealed)
        passed["asked"] = asked
        return {"sign": {who: base64.b64encode(ledger.payload(asked, who)).decode() for who in asked["signers"]}}

    def other_page() -> dict:
        """Carla's wallet signs on a thief's page, which has a key of its own."""
        said, carla = request.get_json(), person("carla")
        wallet, page = (base64.b64decode(said[k]) for k in ("signature", "page_signature"))
        operation = service.signing.requests.take(said["id"], {carla["address"]: wallet})[1]
        try:
            ask_ledger(ledger.add_signature, operation, carla["page"], page)
        except Problem:
            key, tx = Keypair.from_public_key(said["key"]), ""
            if not ledger.practice:
                with service.shared.one_at_a_time:
                    tx = ask_ledger(ledger.try_other_page, operation, carla["page"], key, page)
            text = "Carla's own wallet signed, but the key of the company's page did not. So her signature is worth nothing"
            return {"refusal": {"text": text}, "tx": ledger.explorer(tx)}
        raise Problem("The contract did not refuse.")

    def approve_twice() -> dict:
        try:
            service.signing.begin(person("ben"), "approve", str(int(request.get_json()["batch"])))
        except Problem as problem:
            return {"refusal": _in_words(problem.__cause__), "tx": ""}
        raise Problem("The contract did not refuse.")

    steps = {
        "open": open_account,
        "upload": upload,
        "small-bill": small_bill,
        "small-bill-paid": small_bill_paid,
        "customer-pays": customer_pays,
        "statement": statement,
        "pay-again": lambda: _refused(ledger.try_pay, *_first_payment()),
        "change-amount": change_amount,
        "let-in": lambda: _refused(ledger.try_let_in, bytes.fromhex(service.suppliers.get(SUPPLIER)["payee_hash"])),
        "pass-on-twice": pass_on_twice,
        "pass-on": lambda: _refused(ledger.try_pass_on, *_first_payment()[:3]),
        "other-page": other_page,
        "approve-twice": approve_twice,
    }

    @app.post("/api/demo/do/<step>")
    def do(step: str) -> dict:
        if not g.session:
            abort(401)
        return steps[step]() if step in steps else abort(404)
