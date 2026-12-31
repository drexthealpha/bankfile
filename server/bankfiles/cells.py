"""Amounts, dates and numbers in the cells of a table. A cell that can be read in two ways is never read in one."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime

from . import values
from .grid import Cell

SYMBOLS = {
    "€": {"EUR"},
    "£": {"GBP", "EGP", "LBP", "SYP"},
    "₹": {"INR"},
    "₦": {"NGN"},
    "₺": {"TRY"},
    "₴": {"UAH"},
    "¥": {"JPY", "CNY"},
    "$": None,
}  # None: many countries write $, it only rules out the others in this table
AMOUNT = re.compile(
    r"(?P<open>\()?(?P<a>[-+−]?)(?P<c1>[A-Z]{3}|[^\w\s.,'’()+−-])?(?P<b>[-+−]?)(?P<n>[0-9][0-9.,'’]*|[.,][0-9]+)"
    r"(?P<c2>[A-Z]{3}|[^\w\s.,'’()+−-])?(?P<z>[-−]|CR)?(?P<close>\))?"
)


def _plain_number(text: str, decimal: str) -> str | None:
    """'1.234,50' with ',' -> '1234.50'. None when the thousands marks are not where they belong."""
    whole, mark, part = text.partition(decimal)
    if mark and not part.isdigit():
        return None
    thousands = {c for c in whole if not c.isdigit()}
    if thousands:
        t = re.escape(thousands.pop())
        # Groups of three, or the Indian way: 12,34,567
        if thousands or not re.fullmatch(rf"\d{{1,3}}(?:{t}\d{{3}})+|\d{{1,2}}(?:{t}\d{{2}})+{t}\d{{3}}", whole):
            return None
        whole = "".join(c for c in whole if c.isdigit())
    return (whole or "0") + (f".{part}" if mark else "")


def parse_amount(text: str) -> tuple[str, str, bool]:
    """(digits with marks, currency text, negative) or None when the text is not an amount."""
    m = AMOUNT.fullmatch("".join(text.replace("−", "-").split()))
    if not m or bool(m["open"]) != bool(m["close"]) or (m["c1"] and m["c2"]):
        return None
    return m["n"], m["c1"] or m["c2"] or "", bool(m["open"] or m["z"] or "-" in m["a"] + m["b"])


def decimal_marks(cells: Iterator) -> set[str]:
    """Decimal marks under which every amount written as text makes sense. Empty when there is no text amount."""
    marks, seen = {".", ","}, False
    for cell in cells:
        parsed = None if cell.number is not None or cell.damage else parse_amount(cell.text)
        if parsed and re.search(r"[.,]", parsed[0]):
            seen = True
            marks &= {m for m in ".," if _plain_number(parsed[0], m)}
    return (
        (marks or {".", ","}) if seen else set()
    )  # a mixed file: a person chooses, the lines that do not fit are held


def day(cell: Cell, order: str) -> tuple[str, str]:
    """(YYYY-MM-DD, problem)."""
    if cell.day:
        return cell.day.isoformat(), ""
    if not cell.text:
        return "", ""
    text = re.sub(r"[T ]\d{1,2}:\d{2}.*$", "", cell.text)
    for form in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y.%m.%d",
        "%Y%m%d",
        "%d %b %Y",
        "%d %B %Y",
        "%d-%b-%Y",
        "%b %d, %Y",
        "%B %d, %Y",
    ):
        try:
            return datetime.strptime(text, form).date().isoformat(), ""
        except ValueError:
            continue
    parts = re.fullmatch(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4})", text)
    if parts and order:
        one, two = int(parts[1]), int(parts[3])
        try:
            return date(int(parts[4]), *((two, one) if order == "dmy" else (one, two))).isoformat(), ""
        except ValueError:
            pass
    return "", f"The date {cell.text} cannot be read."


def identifier(cell: Cell, what: str) -> tuple[str, str]:
    """(text, problem) for an account, code or invoice number, where one changed character matters."""
    text = cell.text.removeprefix("'")
    if cell.damage:
        return text, f"The {what} cannot be used: {cell.damage}."
    if cell.day:
        return text, f"The spreadsheet turned the {what} into a date ({text}). Type it as text."
    if cell.number is not None and (abs(cell.number) >= 10**15 or cell.number != cell.number.to_integral_value()):
        return text, f"The spreadsheet stored the {what} as a number and may have lost digits. Type it as text."
    if cell.symbols:
        return text, f"The {what} is a number with a special format, so we cannot tell what you see. Type it as text."
    if cell.number is None and re.fullmatch(r"\d(?:[.,]\d+)?E\+\d+", text, re.I):
        return text, f"The {what} {text} has lost digits in a spreadsheet. Type it as text."
    return text, ""


def amount(cell: Cell, decimal: str) -> tuple[str, str, str]:
    """(plain decimal text, currency text beside it, problem). Never rounds."""
    if cell.damage:
        return "", "", f"The amount cannot be used: {cell.damage}."
    if not cell.text:
        return "", "", "There is no amount."
    if cell.day:
        return "", "", f"The amount is a date ({cell.text})."
    if cell.number is not None:
        text, symbol, negative = format(abs(cell.number), "f"), cell.symbols.rstrip("?").strip(), cell.number < 0
    else:
        parsed = parse_amount(cell.text)
        text = parsed and _plain_number(parsed[0], decimal or ".")
        if not text:
            return "", "", f"The amount {cell.text} is not a plain amount."
        symbol, negative = parsed[1], parsed[2]
    if negative:
        return f"-{text}", symbol, f"The amount {cell.text} is below zero. A credit note cannot be paid."
    if values.to_cents(text) is None:
        return text, symbol, f"The amount {text} has more than two decimals or is too large."
    return text, symbol, "" if values.to_cents(text) else "The amount is zero."


def currency_clash(symbol: str, currency: str) -> bool:
    if not symbol or symbol == currency:
        return False
    if symbol[-1] in SYMBOLS:  # also US$ and the like
        allowed = SYMBOLS[symbol[-1]]
        return currency not in allowed if allowed else any(currency in (s or ()) for s in SYMBOLS.values())
    return True
