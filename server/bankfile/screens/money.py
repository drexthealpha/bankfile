"""The public page where customers pay, and the bank statements."""

import segno
from flask import abort, g, redirect, render_template, request, url_for
from markupsafe import Markup
from stellar_sdk import Asset, TextMemo
from stellar_sdk.sep.stellar_uri import PayStellarUri

from .. import rules
from ..core import Problem
from ..ledger.testnet import PASSPHRASE
from . import xml_file


def add_money(app, service, needs):
    store, ledger = service.store, service.ledger

    @app.get("/pay")
    def pay_page():
        """Public: turns the reference on an invoice into something a wallet can pay. It never says whether an invoice
        exists, and it asks nothing about the customer."""
        reference, amount = request.args.get("reference", ""), request.args.get("amount", "")
        link = picture = error = None
        address = ledger.receiver() if ledger.is_open() else ""
        if address and (reference or amount):
            try:
                reference, cents = service.payment_request(reference, amount)
            except Problem as e:
                error = str(e)
            else:
                amount = rules.money(cents)
                link = PayStellarUri(
                    address,
                    amount=amount,
                    asset=Asset(*ledger.asset.split(":")),
                    memo=TextMemo(reference),
                    message=f"Invoice of {service.company.name}"[:300],
                    network_passphrase=PASSPHRASE,
                ).to_uri()
                picture = Markup(
                    segno.make(link, error="m", micro=False).svg_inline(
                        omitsize=True, border=4, title="Payment code for your wallet"
                    )
                )
        return render_template(
            "pay.html",
            address=address,
            asset=ledger.asset,
            reference=reference,
            amount=amount,
            link=link,
            picture=picture,
            error=error,
            sure=bool(rules.creditor_reference(reference)),
        )

    @app.route("/statements", methods=["GET", "POST"])
    @needs()
    def statements():
        if request.method == "POST":
            service.make_statement(g.user["name"])
            return redirect(url_for("statements"))
        moves = service.book_balance()[1] if ledger.is_open() else []
        received = store.all("SELECT * FROM movements WHERE kind='deposit' ORDER BY id DESC LIMIT 100")
        return render_template(
            "statements.html",
            moves=moves,
            received=received,
            sound=rules.creditor_reference,
            rows=store.all("SELECT id, opening, closing, made_at FROM statements ORDER BY id DESC"),
        )

    @app.get("/statements/<int:number>.xml")
    @needs()
    def statement_file(number):
        row = store.one("SELECT xml FROM statements WHERE id=?", number) or abort(404)
        return xml_file(row["xml"], f"statement-{number}.camt.053.xml")
