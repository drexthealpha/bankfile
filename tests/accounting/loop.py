"""One round between an unedited accounting system and our server on Stellar testnet: bills out, a customer's money in.

`books` is the accounting system. tryton_books.py and odoo_books.py offer the same few steps, each with the buttons that a
person presses there."""

import sys
import time
from dataclasses import dataclass
from decimal import Decimal

from office import Office

from bankfiles import xmlsafe

COMPANY_ACCOUNT, COMPANY_BIC = "NL91ABNA0417164300", "ABNANL2A"
EXPLORER = "https://stellar.expert/explorer/testnet/tx/"


@dataclass(frozen=True)
class Bill:
    supplier: str
    bic: str
    account: str
    amount: Decimal
    reference: str
    known: bool  # whether this supplier told us its Stellar address


BILLS = (
    Bill("Steel Ltd", "COBADEFFXXX", "DE89370400440532013000", Decimal("1250.00"), "INV-2026/0417", True),
    Bill("Bolt SA", "PSSTFRPPXXX", "FR1420041010050500013M02606", Decimal("730.50"), "BOLT/88", True),
    Bill("Unknown BV", "KREDBEBB", "BE85735556927306", Decimal("999.00"), "UNK-5", False),
)
CUSTOMER, INVOICE_AMOUNT = "Mill GmbH", Decimal("480.00")


class Report:
    def __init__(self):
        self.failed = 0

    def step(self, text):
        print(f"\n{text}", flush=True)

    def check(self, claim, holds, detail=""):
        self.failed += not holds
        print(f"  {'PASS' if holds else 'FAIL'}  {claim}" + (f": {detail}" if detail else ""), flush=True)


def run(books, folder):
    """Returns how many checks failed."""
    report = Report()
    name = books.name
    report.step("Our server starts with a new contract on Stellar testnet (about a minute)")
    office = Office(folder / "office")
    try:
        report.step(f"{name}: company, bank account, suppliers, one matching rule. Only once in its life")
        books.set_up(BILLS, office.pay_page)

        report.step(f"{name}: three supplier bills are typed in, and {name} writes its normal bank file")
        file = books.bank_file(BILLS)
        (folder / "payments.pain001.xml").write_bytes(file)
        report.check(f"{name} wrote a bank payment file", b"pain.001" in file, f"{len(file)} bytes")

        report.step(
            "Our server: an order is written down, upload, who ordered sends two suppliers their link, two people approve"
        )
        orders = {bill.account: office.dora.orders(bill.supplier) for bill in BILLS if bill.known}
        office.upload(file)
        for account, order in orders.items():
            office.link(order, account)
        lines = office.pay()
        for supplier, state, tx in lines:
            print(f"        {supplier:12}{state:6}{EXPLORER + tx if tx else ''}")
        report.check(
            "two suppliers are paid, the unknown one waits",
            [state for _, state, _ in lines] == ["paid", "paid", "held"],
        )
        report.check("the same file again is refused", "already uploaded" in office.upload(file))

        report.step(f"{name}: an invoice to a customer. The customer pays it from an ordinary Stellar wallet")
        reference = books.customer_invoice(CUSTOMER, INVOICE_AMOUNT)
        tx = office.customer_pays(reference, f"{INVOICE_AMOUNT:.2f}")
        print(f"        {CUSTOMER:12}{INVOICE_AMOUNT} with reference {reference}  {EXPLORER + tx}")
        time.sleep(8)  # the network's event list is a few seconds late

        report.step(f"Our server makes the bank statement, and {name} imports it with its own importer")
        statement = office.statement()
        (folder / "statement.camt053.xml").write_bytes(statement)
        report.check(
            "the statement fits the bank standard",
            not xmlsafe.schema_errors(xmlsafe.read(statement), "camt.053.001.02"),
        )
        books.take_statement(statement)
        for bill in BILLS:
            if not bill.known:
                books.did_not_happen(bill.supplier)

        report.step(f"What {name} says now")
        state = books.open_amounts()  # {supplier or customer: (word for the state, amount left to pay)}
        for who, (word, left) in state.items():
            print(f"        {who:12}{word:12}{left:>8.2f} left to pay")
        closed = ("paid", 0)
        report.check("both paid bills are closed", all(state[b.supplier] == closed for b in BILLS if b.known))
        report.check("the customer's invoice is closed", state[CUSTOMER] == closed)
        waiting = [(state[b.supplier], b.amount) for b in BILLS if not b.known]
        still_open = all(word != "paid" and left == amount for (word, left), amount in waiting)
        report.check("the bill that was not paid is still open", still_open)
    finally:
        office.stop()
    print(f"\nFiles of this round: {folder}")
    print(
        f"{report.failed} checks failed."
        if report.failed
        else f"Every check passed. {name} was not changed: the hashes follow."
    )
    return report.failed


def main(books, folder):
    sys.exit(bool(run(books, folder)))
