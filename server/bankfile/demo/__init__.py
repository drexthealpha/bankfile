"""The guided demo: one person plays everybody on one page, with a fresh company each time.

It uses the real server, but the page says who it plays. So it is off unless asked for, runs only on this computer, and
never touches the data of a real company."""

import base64
import json
import os
import sys
import threading
import time
from pathlib import Path

from flask import abort, g, request
from stellar_sdk import Keypair

from ..api import download
from ..core import DAY, Problem, ask_ledger
from ..ledger import PayLine

HERE = Path(__file__).resolve().parent
WITHOUT_NETWORK = f"To see the same screens without the network: sh {HERE.parents[1] / 'start.sh'} practice"
FILES = ("bank-file-1.xml", "bank-file-2.xml")
SUPPLIER = "6200000000000000123"  # Steel Ltd in both sample files
DEMO_COIN, DEMO_OPENING = "USD", 2000_00  # a test dollar of our own, and too few of them for the later bills
CUSTOMER_REFERENCE, CUSTOMER_AMOUNT = "RF88 2026 0042", "1480.00"  # as printed on invoice 2026-0042
PEOPLE = ("ana", "ben", "carla", "dora")


def add_demo(app, service, start_session, pages):
    """Adds the steps of the demo to the web server."""
    store, ledger = service.store, service.ledger
    passed = {}  # the bill that is passed on, and what was asked to be signed last

    def person(name):
        return store.one("SELECT * FROM users WHERE name=?", name if name in PEOPLE else "ana")

    @app.before_request
    def play():
        """The demo page names the person it plays in a header."""
        if g.session and (name := request.headers.get("X-Demo-Person")):
            g.user = person(name)

    @app.post("/api/demo/start")
    def start():
        return {"token": start_session(person("ana")["id"])}

    @app.post("/api/demo/again")
    def again():
        """A new demo company, when the keys of this one are in another browser. The program starts itself again."""
        if not g.session:
            abort(401)
        threading.Timer(0.3, os.execve, [sys.executable, sys.orig_argv, os.environ | {"BANKFILE_OPEN": "0"}]).start()
        return {}

    @app.post("/api/demo/as/<name>")
    def play_as(name):
        """Look at the normal pages as one of the people."""
        if not g.session:
            abort(401)
        store.run("UPDATE sessions SET user_id=? WHERE token=?", person(name)["id"], g.session["token"])
        return {}

    def sample(name):
        """The file as the accounting system made it: its last two bills are due in 60 days."""
        later = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 60 * DAY)).encode()
        return (HERE / name).read_bytes().replace(b"2027-05-31", later)

    @app.get("/api/demo/files/<name>")
    def demo_file(name):
        return download(sample(name), name) if name in FILES else abort(404)

    @app.get("/api/demo/state")
    def state():
        if not g.session:
            abort(401)
        return {
            "open": ledger.is_open(),
            "begun": store.one("SELECT 1 FROM users WHERE address IS NOT NULL") is not None,
            "progress": ledger.progress,
            "contract": getattr(ledger, "state", {}).get("contract", ""),
            "files": [_file(f) for f in store.all("SELECT * FROM files ORDER BY id")],
        }

    def _file(file):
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

    def open_account():
        try:
            service.people.open_account("ben")
        except Problem as problem:
            raise Problem(f"{problem} {WITHOUT_NETWORK}") from problem
        return {}

    def upload():
        name = FILES[int(request.get_json()["file"]) - 1]
        file_id = service.files.upload("ana", name, sample(name))
        service.batches.send_ready(file_id)
        return {"file": file_id}

    def customer_pays():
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

    def statement():
        number = service.books.make_statement("ana")
        row = store.one("SELECT * FROM statements WHERE id=?", number)
        return {"opening": row["opening"], "closing": row["closing"], "file": f"/api/statements/{number}.xml"}

    # ---- trying to cheat: a server gone bad skips its own checks and asks the contract directly ----

    def _first_payment():
        sent = store.one("SELECT * FROM sends WHERE state='done' ORDER BY id LIMIT 1") or abort(400)
        frozen = service.batches.lines(sent["batch_id"])
        root = bytes.fromhex(store.one("SELECT root FROM batches WHERE id=?", sent["batch_id"])["root"])
        return root, frozen[json.loads(sent["line_ids"])[0]], list(frozen.values()), sent["body"]

    def _in_words(refusal):
        return {"code": refusal.code, "name": refusal.name, "text": str(refusal)}

    def _refused(call, *args):
        with service.shared.one_at_a_time:
            refusal, tx = ask_ledger(call, *args)
        return {"refusal": _in_words(refusal), "tx": ledger.explorer(tx)}

    def change_amount():
        root, line, batch_lines, sent = _first_payment()
        return _refused(ledger.try_pay, root, line, batch_lines, sent, line.cents * 10)

    def pass_on_twice():
        """Ben approves 100.00 alone. Steel Ltd pays one supplier of its own with that bill, and then another."""
        for address, signature in request.get_json().get("signed", {}).items():
            passed["asked"] = ask_ledger(ledger.add_signature, passed["asked"], address, base64.b64decode(signature))
        if passed and request.get_json():
            service.sending.send_and_wait(passed["asked"])
            (root, line, lines), to = passed["bill"], ledger.other_wallet()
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

    def wallets():
        """Of Ore Ltd, whose key the page made and which signs that it accepts the money, of Truck Co and of Mine Co."""
        said = request.get_json()
        if "address" in said:
            passed["wallet"] = ask_ledger(ledger.draft, "accept_token", [said["address"]], address=said["address"])
            return {"payload": base64.b64encode(ledger.payload(passed["wallet"], said["address"])).decode()}
        (own,) = passed["wallet"]["signers"]
        signed = ask_ledger(ledger.add_signature, passed["wallet"], own, base64.b64decode(said["signature"]))
        service.sending.send_and_wait(signed)
        return {"wallets": [own, ledger.other_wallet(), ledger.other_wallet()]}

    def other_page():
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

    def approve_twice():
        try:
            service.signing.begin(person("ben"), "approve", str(int(request.get_json()["batch"])))
        except Problem as problem:
            return {"refusal": _in_words(problem.__cause__), "tx": ""}
        raise Problem("The contract did not refuse.")

    steps = {
        "open": open_account,
        "upload": upload,
        "wallets": wallets,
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
    def do(step):
        if not g.session:
            abort(401)
        return steps[step]() if step in steps else abort(404)
