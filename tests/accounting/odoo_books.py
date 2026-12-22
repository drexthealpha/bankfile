"""Odoo Community 19.0 with the free bank file add-ons, through its own web interface: the same button methods that its
screens call.

usage: odoo_books.py FOLDER ADDRESS_OF_ODOO, made by odoo.sh"""

import base64
import datetime
import sys
from pathlib import Path

import loop
import requests

DATABASE, USER, PASSWORD = "books", "admin", "admin"  # a throwaway database, reachable only from this computer


class Odoo:
    name = "Odoo"

    def __init__(self, address):
        self.address = address
        self.user = self._rpc("common", "login", DATABASE, USER, PASSWORD)
        self.invoices = {}  # name of supplier or customer -> invoice number in the database

    def _rpc(self, service, method, *args):
        asked = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "call",
            "params": {"service": service, "method": method, "args": args},
        }
        answer = requests.post(self.address + "/jsonrpc", json=asked, timeout=300).json()
        if "error" in answer:
            raise RuntimeError(answer["error"]["data"]["message"])
        return answer.get("result")

    def do(self, model, method, *args, **options):
        return self._rpc("object", "execute_kw", DATABASE, self.user, PASSWORD, model, method, list(args), options)

    def find(self, model, *conditions, fields=("id",), **options):
        return self.do(model, "search_read", [list(c) for c in conditions], list(fields), **options)

    def _named(self, name):
        """The database number of something that Odoo's own data files define."""
        module, _, thing = name.partition(".")
        return self.find("ir.model.data", ("module", "=", module), ("name", "=", thing), fields=["res_id"])[0]["res_id"]

    # ---- once ----

    def set_up(self, bills, pay_page):
        self.do("res.company", "write", [1], {"name": "Test Buyer BV", "country_id": self._named("base.nl")})
        self.do("res.config.settings", "execute", [self.do("res.config.settings", "create", {"chart_template": "nl"})])

        self.bank = self.find("account.journal", ("type", "=", "bank"))[0]["id"]
        bank = self.do("res.bank", "create", {"name": loop.COMPANY_BIC, "bic": loop.COMPANY_BIC})
        self.do("account.journal", "write", [self.bank], {"bank_acc_number": loop.COMPANY_ACCOUNT, "bank_id": bank})
        transfer = self.find("account.payment.method", ("code", "=", "sepa_credit_transfer"))[0]["id"]
        self.do(
            "account.journal",
            "write",
            [self.bank],
            {"outbound_payment_method_line_ids": [[0, 0, {"payment_method_id": transfer}]]},
        )
        self.method = self.find(
            "account.payment.method.line", ("journal_id", "=", self.bank), ("payment_method_id", "=", transfer)
        )[0]["id"]
        self.do(
            "account.payment.method.line",
            "write",
            [self.method],
            {
                "selectable": True,
                "bank_account_link": "fixed",
                "payment_order_ok": True,
                "default_date_prefered": "now",
                "group_lines": False,
            },
        )

        self.note = f"Pay by Stellar: {pay_page}"
        for bill in bills:
            supplier = self.do(
                "res.partner",
                "create",
                {"name": bill.supplier, "is_company": True, "property_outbound_payment_method_line_id": self.method},
            )
            self.do(
                "res.partner.bank",
                "create",
                {"partner_id": supplier, "acc_number": bill.account, "allow_out_payment": True},
            )
        # Community hides its accounting screens, and the statement importer refuses a user without them.
        self.do("res.users", "write", [self.user], {"group_ids": [[4, self._named("account.group_account_user")]]})

    # ---- every day ----

    def _invoice(self, kind, partner, amount, **more):
        line = {"name": "goods", "quantity": 1, "price_unit": float(amount), "tax_ids": [[5]]}
        invoice = self.do(
            "account.move",
            "create",
            {
                "move_type": kind,
                "partner_id": partner,
                "invoice_line_ids": [[0, 0, line]],
                "invoice_date": datetime.date.today().isoformat(),
                **more,
            },
        )
        self.do("account.move", "action_post", [invoice])
        return invoice

    def bank_file(self, bills):
        for bill in bills:
            supplier = self.find("res.partner", ("name", "=", bill.supplier))[0]["id"]
            self.invoices[bill.supplier] = self._invoice("in_invoice", supplier, bill.amount, ref=bill.reference)
        self.do("account.move", "create_account_payment_line", list(self.invoices.values()))
        order = self.find("account.payment.order", ("state", "=", "draft"))[0]["id"]
        self.do("account.payment.order", "draft2open", [order])
        made = self.do("account.payment.order", "open2generated", [order])
        file = (
            made.get("res_id")
            or self.find("account.payment.order", ("id", "=", order), fields=["payment_file_id"])[0]["payment_file_id"][
                0
            ]
        )
        return base64.b64decode(self.find("ir.attachment", ("id", "=", file), fields=["datas"])[0]["datas"])

    def customer_invoice(self, customer, amount):
        """Returns the payment reference that Odoo prints on the invoice."""
        partner = self.do("res.partner", "create", {"name": customer, "is_company": True})
        self.invoices[customer] = self._invoice("out_invoice", partner, amount, narration=self.note)
        return self.find("account.move", ("id", "=", self.invoices[customer]), fields=["payment_reference"])[0][
            "payment_reference"
        ]

    def take_statement(self, statement):
        """Import. Odoo matches the lines by itself, so nobody picks an invoice."""
        bring = self.do(
            "account.statement.import",
            "create",
            {"statement_file": base64.b64encode(statement).decode(), "statement_filename": "statement.xml"},
        )
        self.do("account.statement.import", "import_file_button", [bring])

    def did_not_happen(self, supplier):
        """Nothing to do: Odoo keeps a bill open until a statement says that it was paid."""

    def open_amounts(self):
        found = {
            i["id"]: i
            for i in self.find(
                "account.move", ("id", "in", list(self.invoices.values())), fields=["payment_state", "amount_residual"]
            )
        }
        return {who: (found[i]["payment_state"], found[i]["amount_residual"]) for who, i in self.invoices.items()}


if __name__ == "__main__":
    loop.main(Odoo(sys.argv[2]), Path(sys.argv[1]))
