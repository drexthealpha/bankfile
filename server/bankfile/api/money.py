"""The public page where customers pay, and the bank statements."""

import segno
from flask import abort, g, request

from .. import rules
from . import download, rows


def add_money(app, service, needs, pages):
    store, ledger = service.store, service.ledger

    @app.get("/api/pay")
    def pay():
        """Public: turns the reference on an invoice into something a wallet can pay. It never says whether an invoice
        exists, and it asks nothing about the customer."""
        if not ledger.is_open() or not (request.args.get("reference") or request.args.get("amount")):
            return {}
        reference, cents, address = service.receiving.payment_request(
            request.args.get("reference", ""), request.args.get("amount", "")
        )
        code = segno.make(address, error="m", micro=False).matrix
        return {
            "address": address,
            "asset": ledger.asset,
            "reference": reference,
            "amount": rules.money(cents),
            "code": ["".join("1" if dark else "0" for dark in row) for row in code],
            "sure": bool(rules.creditor_reference(reference)),
        }

    @app.route("/api/statements", methods=["GET", "POST"])
    @needs()
    def statements():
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
    def statement_file(number):
        row = store.one("SELECT xml FROM statements WHERE id=?", number) or abort(404)
        return download(row["xml"], f"statement-{number}.camt.053.xml")
