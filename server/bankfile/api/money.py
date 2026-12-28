"""The public page where customers pay, and the bank statements."""

import segno
from flask import abort, g, request
from stellar_sdk import Asset, TextMemo
from stellar_sdk.sep.stellar_uri import PayStellarUri

from .. import rules
from ..ledger.testnet import PASSPHRASE
from . import download, rows


def add_money(app, service, needs, pages):
    store, ledger = service.store, service.ledger

    @app.get("/api/pay")
    def pay():
        """Public: turns the reference on an invoice into something a wallet can pay. It never says whether an invoice
        exists, and it asks nothing about the customer."""
        address = ledger.receiver() if ledger.is_open() else ""
        answer = {"address": address, "asset": ledger.asset if address else ""}
        if not address or not (request.args.get("reference") or request.args.get("amount")):
            return answer
        reference, cents = service.receiving.payment_request(
            request.args.get("reference", ""), request.args.get("amount", "")
        )
        link = PayStellarUri(
            address,
            amount=rules.money(cents),
            asset=Asset(*ledger.asset.split(":")),
            memo=TextMemo(reference),
            message=f"Invoice of {service.company.name}"[:300],
            network_passphrase=PASSPHRASE,
        ).to_uri()
        squares = [
            "".join("1" if dark else "0" for dark in row) for row in segno.make(link, error="m", micro=False).matrix
        ]
        sure = bool(rules.creditor_reference(reference))
        return answer | {
            "reference": reference,
            "amount": rules.money(cents),
            "link": link,
            "code": squares,
            "sure": sure,
        }

    @app.route("/api/statements", methods=["GET", "POST"])
    @needs()
    def statements():
        if request.method == "POST":
            return {"id": service.books.make_statement(g.user["name"])}
        moves = rows(service.books.book_balance()[1]) if ledger.is_open() else []
        received = rows(store.all("SELECT * FROM movements WHERE kind='deposit' ORDER BY id DESC LIMIT 100"))
        kept = ("id", "kind", "cents", "at", "name", "reference", "payer", "memo")
        return {
            "moves": [{k: m[k] for k in kept} | {"link": ledger.explorer(m["tx"])} for m in moves],
            "received": [
                {k: m[k] for k in ("id", "cents", "at", "payer", "memo")}
                | {"link": ledger.explorer(m["tx"]), "sure": bool(rules.creditor_reference(m["memo"]))}
                for m in received
            ],
            "rows": rows(store.all("SELECT id, opening, closing, made_at FROM statements ORDER BY id DESC")),
            "pay": f"{pages}/#/pay",
        }

    @app.get("/api/statements/<int:number>.xml")
    @needs()
    def statement_file(number):
        row = store.one("SELECT xml FROM statements WHERE id=?", number) or abort(404)
        return download(row["xml"], f"statement-{number}.camt.053.xml")
