"""Tryton 8.2 through its own client library, proteus: the same models and buttons as its screens.

usage: tryton_books.py FOLDER, made by tryton.sh. It holds trytond.conf and the database."""

import datetime
import sys
from pathlib import Path

import loop
from proteus import Model, Report, Wizard, config

get = Model.get


class Tryton:
    name = "Tryton"

    def __init__(self, folder):
        config.set_trytond("books", config_file=str(folder / "trytond.conf"))
        self.bills, self.sold = [], {}

    # ---- once ----

    def set_up(self, bills, pay_page):
        from trytond.modules.account.tests.tools import create_chart, create_fiscalyear, get_accounts
        from trytond.modules.account_invoice.tests.tools import set_fiscalyear_invoice_sequences
        from trytond.modules.company.tests.tools import create_company, get_company

        create_company(currency="EUR")
        create_chart()
        set_fiscalyear_invoice_sequences(create_fiscalyear()).click("create_period")
        self.company, self.accounts = get_company(), get_accounts()
        own = self._bank_account(self.company.party, loop.COMPANY_BIC, loop.COMPANY_ACCOUNT)
        for bill in bills:
            self._bank_account(self._party(bill.supplier), bill.bic, bill.account)

        (journal,) = get("account.journal").find([("code", "=", "STA")], limit=1)
        get("account.statement.journal")(
            name="Stellar", journal=journal, account=self.accounts["cash"], bank_account=own, validation="balance"
        ).save()
        self.journal = get("account.payment.journal")(
            name="Stellar", process_method="sepa", currency=self.company.currency
        )
        self.journal.sepa_bank_account_number = own.numbers[0]
        self.journal.sepa_payable_flavor, self.journal.sepa_receivable_flavor = "pain.001.001.03", "pain.008.001.02"
        self.journal.save()

        # The one matching rule: the text of a line is a payment reference. It serves suppliers and customers alike.
        (remittance,) = get("account.statement.origin.information").find([("name", "=", "camt_remittance_information")])
        rule = get("account.statement.rule")(name="By reference")
        wanted = rule.information_rules.new()
        wanted.key, wanted.char = remittance, r"^(?P<payment_reference>.+)$"
        rule.lines.new().amount = "pending"
        rule.save()

        self.term = get("account.invoice.payment_term")(name="Stellar", description=f"Pay by Stellar: {pay_page}")
        self.term.lines.new().type = "remainder"
        self.term.save()

    @staticmethod
    def _party(name):
        party = get("party.party")(name=name)
        party.save()
        return party

    def _bank_account(self, owner, bic, iban):
        bank = get("bank")(party=self._party("Bank " + bic), bic=bic)
        bank.save()
        account = get("bank.account")(bank=bank, currency=self.company.currency)
        account.owners.append(get("party.party")(owner.id))
        number = account.numbers.new()
        number.type, number.number = "iban", iban
        account.save()
        return account

    # ---- every day ----

    def _invoice(self, kind, party, amount, account, **more):
        invoice = get("account.invoice")(type=kind)
        invoice.party, invoice.invoice_date = party, datetime.date.today()
        for field, value in more.items():
            setattr(invoice, field, value)
        line = invoice.lines.new()
        line.account, line.quantity, line.unit_price = self.accounts[account], 1, amount
        invoice.click("post")
        return invoice

    def bank_file(self, bills):
        for bill in bills:
            (supplier,) = get("party.party").find([("name", "=", bill.supplier)])
            self.bills.append(
                self._invoice(
                    "in",
                    supplier,
                    bill.amount,
                    "expense",
                    reference=bill.reference,
                    supplier_payment_reference=bill.reference,
                )
            )
        pay = Wizard("account.move.line.pay", [line for bill in self.bills for line in bill.lines_to_pay])
        pay.execute("next_")
        pay.execute("next_")
        self.payments = payments = list(pay.actions[0])
        Payment = get("account.payment")
        Payment.click(payments, "submit")
        Payment.click(payments, "approve")
        group = Payment.click(payments, "process_wizard").actions[0]
        group = group[0] if isinstance(group, list) else group
        message = group.sepa_messages[0]
        file = Report("account.payment.sepa.message").execute([message])[1]
        get("account.payment.sepa.message").click([message], "do")
        return file if isinstance(file, bytes) else file.encode()

    def customer_invoice(self, customer, amount):
        """Returns the payment reference that Tryton prints on the invoice."""
        self.sold[customer] = self._invoice("out", self._party(customer), amount, "revenue", payment_term=self.term)
        return self.sold[customer].customer_payment_reference

    def take_statement(self, statement):
        """Import, apply rules, validate, post. Nobody picks an invoice."""
        bring = Wizard("account.statement.import")
        bring.form.file_, bring.form.file_format = statement, "camt_053_001"
        bring.execute("import_")
        found = bring.actions[0][0]
        for button in ("apply_rules", "validate_statement", "post"):
            found.click(button)

    def did_not_happen(self, supplier):
        """A person marks the payment that we held as failed. Until then Tryton counts it as on its way."""
        held = [p for p in self.payments if p.party.name == supplier]
        get("account.payment").click(held, "fail")

    def open_amounts(self):
        invoices = {bill.party.name: bill for bill in self.bills} | self.sold
        for invoice in invoices.values():
            invoice.reload()
        return {who: (invoice.state, invoice.amount_to_pay) for who, invoice in invoices.items()}


if __name__ == "__main__":
    work = Path(sys.argv[1])
    loop.main(Tryton(work), work)
