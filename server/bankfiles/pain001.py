"""Reads ISO 20022 pain.001 customer payment files.

Accepted versions are only those for which we hold the official schema or a real file. In all of them the fields we need
sit in the same place; tests/test_reader.py checks that against the schemas."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from lxml import etree

from . import BadFile, Line, PaymentFile, xmlsafe

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:"
ISO_VERSIONS = tuple(f"pain.001.001.{n:02d}" for n in range(3, 12))
# National forms of version 03, seen in real files. We ship no schema for them.
NATIONAL = {
    "urn:iso:std:iso:20022:tech:xsd:pain.001.002.03": "pain.001.002.03",
    "urn:iso:std:iso:20022:tech:xsd:pain.001.003.03": "pain.001.003.03",
    "http://www.six-interbank-clearing.com/de/pain.001.001.03.ch.02.xsd": "pain.001.001.03.ch.02",
}
VERSIONS = {NAMESPACE + v: v for v in ISO_VERSIONS} | NATIONAL
TRANSFERS = ("TRF", "TRA")  # TRA is a transfer for which the payer also wants an advice
MAX_LINES = 5000


def recognises(data: bytes, filename: str) -> bool:
    return filename.lower().endswith(".xml") or data.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<")


def _text(node: etree._Element, path: str) -> str:
    return " ".join((node.findtext(path) or "").split())


def _account(node: etree._Element) -> tuple[str, bool]:
    """(account, is_iban) from an account element, or ("", False)."""
    if node is None:
        return "", False
    iban = "".join(_text(node, "{*}Id/{*}IBAN").split()).upper()
    return (iban, True) if iban else (_text(node, "{*}Id/{*}Othr/{*}Id"), False)


def _reference(tx: etree._Element) -> tuple[str, bool, bool]:
    """(reference, more than one invoice, from a structured field). Structured references win over free text."""
    documents = [_text(d, "{*}Nb") for d in tx.iterfind("{*}RmtInf/{*}Strd/{*}RfrdDocInf")]
    creditor = [_text(s, "{*}CdtrRefInf/{*}Ref") for s in tx.iterfind("{*}RmtInf/{*}Strd")]
    for found in (documents, creditor):
        found = list(dict.fromkeys(filter(None, found)))
        if found:
            return " + ".join(found), len(found) > 1, True
    return " ".join(" ".join((u.text or "").split()) for u in tx.iterfind("{*}RmtInf/{*}Ustrd")).strip(), False, False


def _remittance(tx: etree._Element) -> list:
    """Every reference as written, spaces included, so that the statement can return it unchanged."""
    found = []
    for path in (
        "{*}RmtInf/{*}Ustrd",
        "{*}RmtInf/{*}Strd/{*}RfrdDocInf/{*}Nb",
        "{*}RmtInf/{*}Strd/{*}CdtrRefInf/{*}Ref",
    ):
        found += [(path.rsplit("}", 1)[1], e.text) for e in tx.iterfind(path) if (e.text or "").strip()]
    return found


def _number(text: str) -> Decimal:
    try:
        value = Decimal(text)
        return value if value.is_finite() else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def _check_totals(node: etree._Element, amounts: list[Decimal], where: str, required: bool, fail: Callable) -> None:
    """Compare the count and sum that the file claims with what is really in it."""
    count, total = _text(node, "{*}NbOfTxs"), _text(node, "{*}CtrlSum")
    if required and not count:
        raise fail("The file does not say how many payments it holds.", "AM18")
    if count and count.lstrip("0") != str(len(amounts)):
        raise fail(f"{where} says {count} payments but holds {len(amounts)}.", "AM18")
    if total:
        try:
            claimed = Decimal(total)
        except InvalidOperation:
            claimed = Decimal("NaN")
        if not claimed.is_finite() or claimed != sum(amounts):
            raise fail(f"{where} says the total is {total} but the lines add up to {sum(amounts)}.", "AM10")


def _is_salary(block: etree._Element, tx: etree._Element) -> bool:
    """Marked with the ISO purpose SALA, for the whole block or for this payment."""
    marks = [_text(node, "{*}PmtTpInf/{*}CtgyPurp/{*}Cd") for node in (block, tx)] + [_text(tx, "{*}Purp/{*}Cd")]
    return "SALA" in marks


def _line(row: int, block_id: str, method: str, date: str, tx: etree._Element, salary: bool) -> Line:
    instructed = tx.find("{*}Amt/{*}InstdAmt")
    account, is_iban = _account(tx.find("{*}CdtrAcct"))
    reference, many, structured = _reference(tx)
    problem = None
    if method not in TRANSFERS:
        problem = "NARR", f"Payment method {method or 'missing'} is not a transfer."
    elif salary:
        problem = "AG01", "This is a salary. Everybody could read its amount on the ledger. Pay it at your bank."
    elif instructed is None:
        problem = "AM12", "There is no plain amount on this line."
    return Line(
        row=row,
        supplier_id=account,
        supplier_is_iban=is_iban,
        name=_text(tx, "{*}Cdtr/{*}Nm"),
        reference=reference,
        many_invoices=many,
        structured=structured,
        date=date,
        problem=problem,
        amount_text="" if instructed is None else (instructed.text or "").strip(),
        currency="" if instructed is None else instructed.get("Ccy", ""),
        payment_info_id=block_id,
        remittance=_remittance(tx),
        instruction_id=_text(tx, "{*}PmtId/{*}InstrId"),
        end_to_end_id=_text(tx, "{*}PmtId/{*}EndToEndId"),
    )


def _with_hour(text: str) -> Any:
    """A day with an hour (DtTm) as UTC. Midnight, or an hour that cannot be read, is the day alone."""
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return text[:10]
    at = at.astimezone(timezone.utc) if at.tzinfo else at
    return at.strftime("%Y-%m-%dT%H:%M:%S").removesuffix("T00:00:00")


def read(data: bytes, filename: str, currency: str) -> PaymentFile:
    try:
        root = xmlsafe.read(data)
    except xmlsafe.BadXml as e:
        raise BadFile(str(e), "FF01") from None
    name = etree.QName(root)
    version = VERSIONS.get(name.namespace)
    if name.localname != "Document" or not version:
        raise BadFile(
            "This is not a payment file we read. We read pain.001 versions 001.03 to 001.11, 002.03, 003.03 "
            "and the Swiss 001.03.ch.02.",
            "FF01",
        )
    top = root.find("{*}CstmrCdtTrfInitn")
    header = None if top is None else top.find("{*}GrpHdr")
    msg_id = "" if header is None else _text(header, "{*}MsgId")

    def fail(reason: str, code: str) -> Any:
        return BadFile(reason, code, msg_id[:35], version)

    if not msg_id or len(msg_id) > 35:
        raise fail("The file has no usable message number (MsgId).", "FF01")
    errors = xmlsafe.schema_errors(root, version)
    notes = [f"This file departs from the official format, {e}" for e in (errors or [])[:3]]
    if errors is None:
        notes = [f"We read {version}, but have no official schema here to check the file against."]
    result = PaymentFile(version, msg_id, notes=notes)
    everything = []
    for block in top.iterfind("{*}PmtInf"):
        block_id, method = _text(block, "{*}PmtInfId"), _text(block, "{*}PmtMtd")
        date = (_text(block, "{*}ReqdExctnDt/{*}Dt") or _text(block, "{*}ReqdExctnDt"))[:10]
        date = date or _with_hour(_text(block, "{*}ReqdExctnDt/{*}DtTm"))
        result.debtor_accounts.add(_account(block.find("{*}DbtrAcct"))[0])
        if not method:
            raise fail("The file departs from the official format: a payment block has no payment method.", "FF01")
        amounts = []
        for tx in block.iterfind("{*}CdtTrfTxInf"):
            if len(result.lines) >= MAX_LINES:
                raise fail(f"The file holds more than {MAX_LINES} payments.", "AM18")
            result.lines.append(_line(len(result.lines) + 1, block_id, method, date, tx, _is_salary(block, tx)))
            # An amount given in another currency's worth cannot be paid, but the file's total counts it.
            amounts.append(_number(result.lines[-1].amount_text or _text(tx, "{*}Amt/{*}EqvtAmt/{*}Amt")))
        _check_totals(block, amounts, f"Payment block {block_id}", False, fail)
        everything += amounts
    if not result.lines:
        raise fail("The file holds no payments.", "AM18")
    _check_totals(header, everything, "The file", True, fail)
    return result
