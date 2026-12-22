"""The guided demo: one person plays clerk, two approvers, supplier and customer on one page, with a fresh company each time.

It is a way through the real server, not a copy of it. Every step calls the same functions, every signature is made in
the browser, and the contract judges every payment. Only the sign-in is different: the page says who it plays. That is
why this mode is off unless it is asked for, runs only on this computer, and never touches the data of a real company."""

import json
import secrets
import time
from pathlib import Path

from flask import abort, g, redirect, render_template, request, send_from_directory, url_for

from ..core import Problem
from ..wallet_web import go_to_name

HERE = Path(__file__).resolve().parent
WITHOUT_NETWORK = f"To see the same screens without the network: sh {HERE.parents[1] / 'start.sh'} practice"
FILES = ("bank-file-1.xml", "bank-file-2.xml")
SUPPLIER = "DE89370400440532013000"  # Steel Ltd in both sample files
CUSTOMER_REFERENCE, CUSTOMER_AMOUNT = (
    "RF88 2026 0042",
    "480.00",
)  # as an accounting system prints it on invoice 2026-0042
PEOPLE = ("ana", "ben", "carla")
COOKIE = "bankfile_demo"


def add_demo(app, service, digest):
    """Adds the page and its steps to the web server. `digest` turns a session token into what the database keeps."""
    store, ledger = service.store, service.ledger

    def session():
        token = request.cookies.get(COOKIE)
        return token and store.one(
            "SELECT * FROM sessions WHERE token=? AND expires>?", digest(token), int(time.time())
        )

    def person(name):
        return store.one("SELECT * FROM users WHERE name=?", name if name in PEOPLE else "ana")

    @app.before_request
    def play():
        """The demo page names the person it plays in a header. The normal screens use the person last chosen."""
        g.session = session()
        if g.session:
            name = request.headers.get("X-Demo-Person")
            g.user = person(name) if name else store.one("SELECT * FROM users WHERE id=?", g.session["user_id"])

    @app.get("/demo")
    def demo():
        if moved := go_to_name():
            return moved
        token = None
        if not g.session:
            token = secrets.token_urlsafe(32)
            store.run(
                "INSERT INTO sessions VALUES(?,?,?,?)",
                digest(token),
                person("ana")["id"],
                secrets.token_urlsafe(24),
                int(time.time()) + 8 * 3600,
            )
            g.session = store.one("SELECT * FROM sessions WHERE token=?", digest(token))
        g.user = None  # no menu of a signed-in person on this page
        answer = app.make_response(
            render_template("demo.html", company_id=service.company.id, explorer_site=ledger.explorer_site)
        )
        if token:
            answer.set_cookie(COOKIE, token, httponly=True, samesite="Strict")
        return answer

    @app.get("/demo/as/<name>")
    def play_as(name):
        """Look at the normal screens as one of the three people."""
        if not g.session:
            return redirect("/demo")
        store.run("UPDATE sessions SET user_id=? WHERE token=?", person(name)["id"], g.session["token"])
        return redirect("/")

    @app.get("/demo/files/<name>")
    def demo_file(name):
        return send_from_directory(HERE, name) if name in FILES else abort(404)

    @app.get("/demo/state")
    def state():
        if not g.session:
            abort(403)
        return {
            "open": ledger.is_open(),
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
                {k: line[k] for k in ("name", "account", "reference", "cents", "state", "hold", "reason")}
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
            service.open_account("ben")
        except Problem as problem:
            raise Problem(f"{problem} {WITHOUT_NETWORK}") from problem
        return {}

    def upload():
        name = FILES[int(request.get_json()["file"]) - 1]
        return {"file": service.upload("ana", name, (HERE / name).read_bytes())}

    def invite():
        return {"token": service.invite(person("ben"), SUPPLIER)}

    def batch():
        return {"batch": service.make_batch("ana", int(request.get_json()["file"]))}

    def customer_pays():
        """The customer is played here. Everything after the payment is the server's normal work."""
        reference, cents = service.payment_request(CUSTOMER_REFERENCE, CUSTOMER_AMOUNT)
        with service.sending:
            tx = service._ledger(ledger.play_customer, cents, reference)
        return {"tx": ledger.explorer(tx), "page": url_for("pay_page", reference=reference, amount=CUSTOMER_AMOUNT)}

    def statement():
        number = service.make_statement("ana")
        row = store.one("SELECT * FROM statements WHERE id=?", number)
        return {"opening": row["opening"], "closing": row["closing"], "file": f"/statements/{number}.xml"}

    # ---- trying to cheat: a server gone bad skips its own checks and asks the contract directly ----

    def _first_payment():
        sent = store.one("SELECT * FROM sends WHERE state='done' ORDER BY id LIMIT 1") or abort(400)
        frozen = service._batch_lines(sent["batch_id"])
        root = bytes.fromhex(store.one("SELECT root FROM batches WHERE id=?", sent["batch_id"])["root"])
        return root, frozen[json.loads(sent["line_ids"])[0]], list(frozen.values()), sent["body"]

    def _in_words(refusal):
        return {"code": refusal.code, "name": refusal.name, "text": str(refusal)}

    def _refused(call, *args):
        with service.sending:
            refusal, tx = service._ledger(call, *args)
        return {"refusal": _in_words(refusal), "tx": ledger.explorer(tx)}

    def pay_again():
        return _refused(ledger.try_pay, *_first_payment())

    def change_amount():
        root, line, batch_lines, sent = _first_payment()
        return _refused(ledger.try_pay, root, line, batch_lines, sent, line.cents * 10)

    def swap_address():
        return _refused(ledger.try_change, bytes.fromhex(service._supplier(SUPPLIER)["payee_hash"]))

    def approve_twice():
        try:
            service.begin(person("ben"), "approve", str(int(request.get_json()["batch"])))
        except Problem as problem:
            return {"refusal": _in_words(problem.__cause__), "tx": ""}
        raise Problem("The contract did not refuse.")

    steps = {
        "open": open_account,
        "upload": upload,
        "invite": invite,
        "batch": batch,
        "customer-pays": customer_pays,
        "statement": statement,
        "pay-again": pay_again,
        "change-amount": change_amount,
        "swap-address": swap_address,
        "approve-twice": approve_twice,
    }

    @app.post("/demo/do/<step>")
    def do(step):
        if not g.session or not secrets.compare_digest(request.headers.get("X-Csrf", ""), g.session["csrf"]):
            abort(403)
        return steps[step]() if step in steps else abort(404)
