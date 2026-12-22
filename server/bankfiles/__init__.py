"""Reads payment files and writes the answers to them. README.md shows it in ten lines.

Every reader turns its own file kind into the same `PaymentFile`; whoever pays sees nothing else.

To add a reader, write a module here with two functions and add its name to READERS:

    recognises(data: bytes, filename: str) -> bool
    read(data: bytes, filename: str, currency: str) -> PaymentFile      # raises BadFile to refuse the whole file

A reader reports what the file says. It does not decide about duplicates, suppliers or approval; whoever pays does.
"""

import importlib
from dataclasses import dataclass, field

READERS = ("pain001", "table")  # tried in this order


class BadFile(ValueError):
    """The whole file is refused. `code` is an ISO 20022 external status reason code, NARR when none fits."""

    def __init__(self, reason, code="NARR", msg_id="", version=""):
        super().__init__(reason)
        self.reason, self.code, self.msg_id, self.version = reason, code, msg_id, version


@dataclass
class Line:
    """One payment as written in the file."""

    row: int  # position in the original file, counted from 1, shown to the clerk
    supplier_id: str  # what the file uses to name the supplier: IBAN, other account number or supplier code
    name: str
    reference: str  # invoice reference exactly as written, "" when there is none
    amount_text: str  # plain decimal text such as "730.50"; never rounded by a reader
    currency: str  # three letter code, "" when missing
    supplier_is_iban: bool = False  # True: check it with values.iban_ok
    date: str = ""  # requested payment date as YYYY-MM-DD, "" for today
    many_invoices: bool = False  # the reader knows the line names more than one invoice, so it must not count as one
    structured: bool = False  # the reference comes from a field that holds one invoice number and nothing else
    # (False is always safe: whoever pays then checks the text)
    salary: bool = False  # the file marks the payment as a salary, so its whole text is the reference
    problem: tuple[str, str] | None = None  # (ISO code, plain reason) when the reader already knows it cannot be paid
    # Only bank files have these. They go back in the statement so the accounting system can match the line.
    payment_info_id: str = ""
    instruction_id: str = ""
    # The invoice text exactly as the file has it: [("Ustrd", text), ("Nb", document number), ("Ref", creditor reference)].
    remittance: list[tuple[str, str]] = field(default_factory=list)
    end_to_end_id: str = ""


@dataclass
class PaymentFile:
    version: str  # "pain.001.001.03", "csv", "xlsx"
    msg_id: str  # the file's own number; a table without one uses "" and the server gives it one
    lines: list[Line] = field(default_factory=list)
    debtor_accounts: set[str] = field(default_factory=set)  # empty when the file does not name the paying account
    notes: list[str] = field(default_factory=list)  # remarks for the clerk that do not stop payment


def reader_for(data: bytes, filename: str):
    """The first reader that recognises the file."""
    for name in READERS:
        reader = importlib.import_module(f"{__name__}.{name}")  # here, because the readers import this module
        if reader.recognises(data, filename):
            return reader
    raise BadFile("We do not read this kind of file. We read bank payment files (pain.001), CSV and .xlsx.", "FF01")


def read(data: bytes, filename: str = "", currency: str = "", **options) -> PaymentFile:
    """Read a file. `currency` is for a table without a currency column; a bank file names its own."""
    return reader_for(data, filename).read(data, filename, currency, **options)
