"""The first page, the company account, approvers and their signatures, and the log."""

import hashlib
import time

from flask import g, redirect, render_template, request, url_for
from stellar_sdk import Keypair
from stellar_sdk.exceptions import BadSignatureError

from ..core import Problem
from . import signature_in


def add_office(app, service, needs):
    store, ledger = service.store, service.ledger

    def wallet_words():
        """What a wallet shows and signs to prove whose address it is. The code belongs to this sign-in only."""
        return f"BankFile: I approve payments with this wallet. Code: {g.session['csrf']}"

    @app.get("/")
    @needs()
    def home():
        is_open = ledger.is_open()
        files = store.all(
            "SELECT f.*, COUNT(l.id) AS n, COALESCE(SUM(l.state='paid'),0) AS paid, COALESCE(SUM(l.state='held'),0) AS held,"
            " COALESCE(SUM(l.state='refused'),0) AS refused, COALESCE(SUM(l.state IN ('ready','batched','sending')),0) AS open"
            " FROM files f LEFT JOIN lines l ON l.file_id=f.id GROUP BY f.id ORDER BY f.id DESC LIMIT 100"
        )
        waiting = store.all("SELECT * FROM batches WHERE state='waiting' ORDER BY id")
        balance = paused = left = fees = None
        if is_open:
            fees = service._ledger(service.fee_report)
            balance, paused, left = (
                service._ledger(call) for call in (ledger.balance, ledger.paused, ledger.left_for_one)
            )
        return render_template(
            "home.html",
            is_open=is_open,
            files=files,
            waiting=waiting,
            balance=balance,
            paused=paused,
            left=left,
            fees=fees,
            approvers=store.all("SELECT * FROM users WHERE role='approver' ORDER BY id"),
            ready=len(service.approvers()) >= 2,
            wallet_words=wallet_words(),
        )

    @app.post("/account/open")
    @needs("approver")
    def open_account():
        service.open_account(g.user["name"])
        return redirect(url_for("home"))

    @app.post("/me/key")
    @needs("approver")
    def register_key():
        body = request.get_json()
        address, signature = str(body.get("address", "")), signature_in(body)
        if g.user["address"]:
            raise Problem("You already have an approval key.")
        text = (
            f"Stellar Signed Message:\n{wallet_words()}"  # as wallets sign a text (SEP-53)
            if body.get("wallet")
            else f"bankfile approval key {address} {g.session['csrf']}"
        )
        try:
            Keypair.from_public_key(address).verify(hashlib.sha256(text.encode()).digest(), signature)
        except (ValueError, BadSignatureError):
            raise Problem("The key check failed.") from None
        if store.one("SELECT 1 FROM users WHERE address=?", address):
            raise Problem("Another approver signs with this address. Each approver needs an own one.")
        store.run("UPDATE users SET address=? WHERE id=?", address, g.user["id"])
        store.note(g.user["name"], f"signs with {address}")
        return {"ok": True}

    @app.post("/sign/begin")
    @needs("approver")
    def sign_begin():
        body = request.get_json()
        return service.begin(g.user, str(body["purpose"]), str(body.get("subject", "")))

    @app.post("/sign/finish")
    @needs("approver")
    def sign_finish():
        body = request.get_json()
        return {"tx": service.finish(g.user, str(body["id"]), signature_in(body))}

    @app.get("/approvers")
    @needs()
    def approvers():
        """Who may approve. Two approvers together can replace, add or remove one."""
        current = service._ledger(ledger.approvers) if ledger.is_open() else []
        return render_template(
            "approvers.html",
            people=service.approvers(),
            current=current,
            now=time.time(),
            changes=service.approver_changes() if current else [],
            wait=ledger.change_wait,
        )

    @app.get("/log")
    @needs()
    def log():
        return render_template("log.html", rows=store.all("SELECT * FROM log ORDER BY id DESC LIMIT 500"))
