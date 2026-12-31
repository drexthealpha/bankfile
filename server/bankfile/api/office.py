"""The first page, the people of the company, their keys and signatures, and the log."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from flask import g, request
from stellar_sdk import Keypair, StrKey
from stellar_sdk.exceptions import BadSignatureError

from ..core import Problem, ask_ledger
from . import rows, signature_in

if TYPE_CHECKING:
    from flask import Flask

    from ..service import Service


def add_office(app: Flask, service: Service, needs: Callable) -> Any:
    store, ledger = service.store, service.ledger

    def page_words() -> str:
        return f"bankfile page key {g.session['nonce']}"

    def me() -> dict:
        user = {name: g.user[name] or "" for name in ("name", "role", "address", "page")}
        mine = user["address"] or user["page"]
        known = ledger.is_open() and mine and ask_ledger(ledger.people).get(mine) == user["page"]
        return user | {"known": bool(known), "page_words": page_words()}

    @app.get("/api/home")
    @needs()
    def home() -> dict:
        answer = {"me": me(), "open": ledger.is_open()}
        people = rows(store.all("SELECT name, role, address, page FROM users ORDER BY id"))
        if not answer["open"]:
            return answer | {"people": people, "ready": len(service.people.approvers()) >= 2}
        ask = ask_ledger
        return answer | {
            "balance": ask(ledger.balance),
            "paused": ask(ledger.paused),
            "aside": {"now": ask(ledger.all_aside), "suppliers": service.batches.limits()},
            "left": ask(ledger.left_for_one),
            "fees": ask(service.sending.fee_report),
            "waiting": rows(store.all("SELECT * FROM batches WHERE state='waiting' ORDER BY id")),
            "offers": [
                dict(line) | {"offer": offer}
                for line in store.all(
                    "SELECT l.id, l.name, l.reference, l.cents, l.date FROM lines l JOIN batches b ON b.id=l.batch_id"
                    " WHERE l.state='batched' AND b.state='approved' ORDER BY l.date"
                )
                if (offer := service.batches.offered(line["id"]))
            ],
            "unknown": len(service.orders.unknown_accounts()),
            "files": rows(
                store.all(
                    "SELECT f.id, f.filename, f.msg_id, f.state, f.uploaded_at, f.uploaded_by, COUNT(l.id) AS lines,"
                    " COALESCE(SUM(l.state='paid'),0) AS paid, COALESCE(SUM(l.state='held'),0) AS held,"
                    " COALESCE(SUM(l.state='refused'),0) AS refused,"
                    " COALESCE(SUM(l.state='held' AND l.hold IN ('doubt','repeat')),0) AS doubts,"
                    " COALESCE(SUM(l.state IN ('ready','batched','sending')),0) AS open, COALESCE(SUM(l.cents),0) AS cents"
                    " FROM files f LEFT JOIN lines l ON l.file_id=f.id GROUP BY f.id ORDER BY f.id DESC LIMIT 100"
                )
            ),
        }

    @app.post("/api/open")
    @needs("approver")
    def open_account() -> dict:
        service.people.open_account(g.user["name"])
        return {}

    @app.post("/api/key")
    @needs()
    def register_key() -> dict:
        """The key of this person's page and an approver's wallet. No proof is needed that it is his: two approvers
        let it in."""
        body = request.get_json()
        page, address = str(body.get("page", "")), str(body.get("address", "")) or g.user["address"]
        try:
            words = hashlib.sha256(page_words().encode()).digest()
            Keypair.from_public_key(page).verify(words, signature_in(body, "page_signature"))
        except (ValueError, BadSignatureError):
            raise Problem("The key check failed.") from None
        if g.user["role"] != "approver":
            address = None
        elif address and address != g.user["address"]:
            if not StrKey.is_valid_ed25519_public_key(address):
                raise Problem("This is not the address of a wallet.")
        if store.one("SELECT 1 FROM users WHERE id<>? AND (address=? OR page=?)", g.user["id"], address, page):
            raise Problem("Someone else here uses this wallet. Everybody needs their own.")
        store.run("UPDATE users SET address=?, page=? WHERE id=?", address, page, g.user["id"])
        store.note(g.user["name"], f"linked the wallet {address or page}")
        return {}

    @app.post("/api/sign/begin")
    @needs()
    def sign_begin() -> dict:
        body = request.get_json()
        return service.signing.begin(g.user, str(body["purpose"]), str(body.get("subject", "")))

    @app.post("/api/sign/finish")
    @needs()
    def sign_finish() -> dict:
        body = request.get_json()
        signatures = signature_in(body), signature_in(body, "page_signature")
        return {"tx": service.signing.finish(g.user, str(body["id"]), *signatures)}

    @app.get("/api/people")
    @needs()
    def people() -> dict:
        """Who may do what. The contract keeps the list, and two approvers together can change it."""
        users = rows(store.all("SELECT name, role, address, page FROM users ORDER BY id"))
        counted = ask_ledger(ledger.people) if ledger.is_open() else {}
        return {
            "me": me(),
            "users": users,
            "counted": [{"address": address, "page": page} for address, page in counted.items()],
            "changes": [
                {"remove": remove, "add": add, "page": page, "by": c.by, "ready_at": c.ready_at}
                for remove, add, page, c in (service.people.changes() if counted else [])
            ],
        }

    @app.get("/api/log")
    @needs()
    def log() -> dict:
        return {"rows": rows(store.all("SELECT * FROM log ORDER BY id DESC LIMIT 500"))}
