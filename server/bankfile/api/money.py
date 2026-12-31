"""The public page where customers pay, and the bank statements."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from flask import abort, g, request

from .. import rules
from . import download, rows

if TYPE_CHECKING:
    from flask import Flask, Response

    from ..service import Service


def add_money(app: Flask, service: Service, needs: Callable, pages: str) -> Any:
    store, ledger = service.store, service.ledger

    @app.get("/api/pay")
    def pay() -> dict:
        """Public: turns the reference on an invoice into something a wallet can pay. It never says whether an invoice
        exists, and it asks nothing about the customer."""
        if not ledger.is_open() or not (request.args.get("reference") or request.args.get("amount")):
            return {}
        reference, cents, address = service.receiving.payment_request(
            request.args.get("reference", ""), request.args.get("amount", "")
        )
        return {
            "address": address,
            "asset": ledger.asset,
            "reference": reference,
            "amount": rules.money(cents),
            "sure": bool(rules.creditor_reference(reference)),
        }

    @app.route("/api/statements", methods=["GET", "POST"])
    @needs()
    def statements() -> dict:
        if request.method == "POST":
            return {"id": service.books.make_statement(g.user["name"])}
        moves = rows(service.books.book_balance()[1]) if ledger.is_open() else []
        kept = ("id", "kind", "cents", "at", "name", "reference", "payer", "memo")
        return {
            "moves": [{k: m[k] for k in kept} | {"link": ledger.explorer(m["tx"])} for m in moves],
            "rows": rows(store.all("SELECT id, opening, closing, made_at FROM statements ORDER BY id DESC")),
            "pay": f"{pages}/#/pay",
        }

    @app.get("/api/statements/<int:number>.xml")
    @needs()
    def statement_file(number: str) -> Response:
        row = store.one("SELECT xml FROM statements WHERE id=?", number) or abort(404)
        return download(row["xml"], f"statement-{number}.camt.053.xml")
