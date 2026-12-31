"""Reads payment lists kept as CSV or .xlsx, with any column order and any header names.

A table does not say which column is the invoice number or whether 1.234 is one or a thousand. `look` suggests, a person
confirms a `Mapping`, `remember` keeps it, and `read` refuses with `NeedsMapping` as long as anything is open.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from typing import Any

from . import BadFile, Line, PaymentFile, cells, values, xmlsafe
from .csv_grid import csv_grids
from .grid import EMPTY, Cell, Grid, Question, Row, letter
from .header_words import SETTLED, TOTAL, WORDS
from .xlsx_grid import xlsx_grids

MAX_LINES = 5000
HEADER_SEARCH = 40  # rows at the top in which we look for the header row
FIELDS = ("supplier", "name", "reference", "amount", "currency", "date")
REQUIRED = ("supplier", "amount")


class NeedsMapping(BadFile):
    """Not a bad file: a person must first confirm what the columns mean. `look` holds what to show and what to ask."""

    def __init__(self, look: Look) -> None:
        super().__init__(
            "Tell us what the columns mean first. " + " ".join(q.text for q in look.questions), "NARR", "", look.version
        )
        self.look = look


@dataclass(frozen=True)
class Mapping:
    """What a person confirmed about a table. Positions are counted from 0, rows from 1."""

    columns: dict  # field of FIELDS -> column position
    header_row: int | None  # None when the file has no header row
    confirmed_by: str
    signature: str = ""  # of the header row, or of the whole file when there is no header row
    sheet: str = ""  # empty for CSV
    currency: str = ""  # for every line, only when no column holds it
    decimal: str = ""  # "." or ",", needed when amounts are written as text
    date_order: str = ""  # "dmy" or "mdy", needed when dates are written like 03/04/2026
    encoding: str = ""  # needed when a CSV is not UTF-8
    delimiter: str = ""  # needed when a CSV can be split in two ways


@dataclass
class Look:
    """What a person needs to see to confirm a mapping."""

    version: str
    sheets: list  # names of the sheets with something in them, hidden ones marked in `notes`
    sheet: str
    header_row: int | None
    headers: list  # (position, letter, header text, first values below it)
    suggested: dict  # field -> column position; a field with no or several candidates is left out
    questions: list
    notes: list


@dataclass
class TableFile(PaymentFile):
    skipped: list = field(default_factory=list)  # (row, reason) for every row with content that is not a payment


def _words(text: str) -> str:
    """Header text for comparing: no case, accents, punctuation or camelCase."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text.partition("(")[0].strip() or text)  # "Amount (required)" is Amount
    text = re.sub(r"['’]s\b", "", text)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", text.replace("_", " ").casefold()))


def _signature(header: list) -> str:
    """Fingerprint of a header row. The order counts, so a moved column asks for a new confirmation."""
    names = [" ".join(c.text.split()).casefold() for c in header]
    while names and not names[-1]:
        names.pop()
    digest = hashlib.sha256()
    for name in names:
        digest.update(len(name.encode()).to_bytes(4, "big") + name.encode())
    return digest.hexdigest()


def grids(data: bytes, encoding: str = "", delimiter: str = "") -> tuple[list[Grid], list[Question]]:
    """Every table in the file, and the questions that must be answered before its text can be trusted."""
    if len(data) > xmlsafe.MAX_BYTES:
        raise BadFile(f"The file is larger than {xmlsafe.MAX_BYTES // 1024 // 1024} MB.", "FF01")
    if data.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
        try:
            return xlsx_grids(data), []
        except BadFile:
            raise
        except (ValueError, IndexError, KeyError, TypeError) as e:  # a number or a place that makes no sense
            raise BadFile("This workbook is damaged.", "FF01", version="xlsx") from e
    if not data.strip():
        raise BadFile("The file is empty.", "FF01", version="csv")
    return csv_grids(data, encoding, delimiter)


# ---- Looking and confirming ----


def _guess_header(rows: list[Row]) -> int | None:
    """Position of the row that looks most like headers, or None. Only a suggestion."""
    known = {w for tiers in WORDS.values() for tier in tiers for w in tier}
    best: tuple[int, int | None] = (0, None)
    for at, row in enumerate(rows[:HEADER_SEARCH]):
        filled = [c for c in row.cells if c.text]
        if len(filled) < 2 or any(c.number is not None or cells.parse_amount(c.text) or "@" in c.text for c in filled):
            continue
        score = len(filled) + 5 * sum(_words(c.text) in known for c in filled)
        if score > best[0]:
            best = (score, at)
    return best[1]


def _suggest(headers: list[Cell]) -> dict:
    """Field -> column, only where exactly one column fits best. Two equal candidates mean no suggestion."""
    names, result = [_words(c.text) for c in headers], {}
    for name, tiers in WORDS.items():
        for tier in tiers:
            word = next((w for w in tier if w in names), None)
            if word:
                fits = [i for i, n in enumerate(names) if n in tier]
                if len(fits) == 1:
                    result[name] = fits[0]
                break
    return result


def _cell(row: Row, at: int | None) -> Cell:
    return row.cells[at] if at is not None and at < len(row.cells) else EMPTY


def _find(tables: list[Grid], signature: str) -> list[tuple[Grid, Row]]:
    """Tables with this header row, visible ones first."""
    found = []
    for grid in tables:
        row = next(
            (r for r in grid.rows[:HEADER_SEARCH] if any(c.text for c in r.cells) and _signature(r.cells) == signature),
            None,
        )
        if row:
            found.append((grid, row))
    return [f for f in found if not f[0].hidden] or found


def look(data: bytes, filename: str = "", mapping: Mapping | None = None) -> Look:
    """Describe the table, suggest a mapping and list what is still open. `mapping` holds the answers given so far."""
    given = mapping or Mapping({}, None, "")
    tables, questions = grids(data, given.encoding, given.delimiter)
    shown = [g for g in tables if not g.hidden] or tables
    grid = next((g for g in tables if mapping and g.sheet == mapping.sheet), shown[0])
    if len(shown) > 1 and not given.sheet:
        questions.append(
            Question(
                "sheet",
                "The workbook has more than one sheet with data. Choose the one with the payments.",
                tuple(g.sheet for g in shown),
            )
        )
    notes = [f'The sheet "{g.sheet}" is hidden.' for g in tables if g.hidden]
    if mapping:
        header = next((r for r in grid.rows if r.number == mapping.header_row), None)
    else:
        at = _guess_header(grid.rows)
        header = None if at is None else grid.rows[at]
    body = [r for r in grid.rows if any(c.text for c in r.cells) and (not header or r.number > header.number)]
    width = max((len(r.cells) for r in ([header] if header else []) + body), default=0)
    headers = [
        (i, letter(i), _cell(header, i).text if header else "", [_cell(r, i).text for r in body[:3]])
        for i in range(width)
    ]
    suggested = dict(given.columns) or _suggest(header.cells if header else [])
    if not header and not mapping:
        notes.append("We found no header row, so this mapping holds for this file only.")
    for name in REQUIRED:
        if name not in given.columns:
            questions.append(Question(name, f"Confirm which column holds the {name}.", tuple(range(width))))
    if "currency" not in given.columns and not given.currency:
        questions.append(
            Question("currency", "Confirm the currency column, or one currency for every line.", tuple(range(width)))
        )
    amount, when = suggested.get("amount"), suggested.get("date")
    if amount is not None and not given.decimal:
        marks = cells.decimal_marks(_cell(r, amount) for r in body)
        if marks:
            sample = next(
                c.text for r in body if re.search(r"[.,]", (c := _cell(r, amount)).text) and cells.parse_amount(c.text)
            )
            questions.append(
                Question("decimal", f"Is the decimal mark in {sample} a point or a comma?", tuple(sorted(marks)))
            )
    if (
        when is not None
        and not given.date_order
        and any(not _cell(r, when).day and re.match(r"\d{1,2}([/.-])\d{1,2}\1\d{4}", _cell(r, when).text) for r in body)
    ):
        questions.append(Question("date_order", "Do the dates start with the day or with the month?", ("dmy", "mdy")))
    return Look(
        grid.version,
        [g.sheet for g in tables if g.sheet],
        grid.sheet,
        header.number if header else None,
        headers,
        suggested,
        questions,
        notes,
    )


def layout(data: bytes, sheet: str = "", encoding: str = "", delimiter: str = "") -> Look:
    """`look` for another sheet, letter set or separator than the one we would choose."""
    tables, _ = grids(data, encoding, delimiter)
    shown = [g for g in tables if not g.hidden] or tables
    grid = next((g for g in tables if g.sheet == sheet), shown[0])
    at = _guess_header(grid.rows)
    return look(
        data,
        "",
        Mapping(
            {},
            None if at is None else grid.rows[at].number,
            "",
            sheet=grid.sheet if sheet else "",
            encoding=encoding,
            delimiter=delimiter,
        ),
    )


def confirm(data: bytes, columns: dict, who: str, header_row: int | None, **answers: Any) -> Mapping:
    """Turn a person's answers into a mapping for this file, and for later files with the same header row."""
    if not who or set(columns) - set(FIELDS) or any(not isinstance(c, int) or c < 0 for c in columns.values()):
        raise ValueError("a mapping needs a person and known columns")
    tables, _ = grids(data, answers.get("encoding", ""), answers.get("delimiter", ""))
    shown = [g for g in tables if not g.hidden] or tables
    if len(shown) == 1:
        answers.setdefault("sheet", shown[0].sheet)
    grid = next((g for g in tables if g.sheet == answers.get("sheet")), shown[0])
    if header_row is None:
        signature = hashlib.sha256(data).hexdigest()
    else:
        header = next((r for r in grid.rows if r.number == header_row), None)
        if header is None:
            raise ValueError("there is no such row")
        signature = _signature(header.cells)
    mapping = Mapping(dict(columns), header_row, who, signature, **answers)
    still = look(data, "", mapping)
    if still.questions:
        raise NeedsMapping(still)
    return mapping


def remember(store: Any, mapping: Mapping) -> None:
    """Keep a confirmed mapping, in `store.put(name, value)`. A file without headers is never remembered."""
    if mapping.header_row is not None:
        store.put(f"table:{mapping.signature}", asdict(mapping))


def recall(store: Any, data: bytes) -> Mapping | None:
    """The mapping a person confirmed before for this header row, placed on this file, or None."""
    signs = [""] + ([] if data.startswith(b"PK") else list(",;\t|"))
    for delimiter in signs:
        try:
            tables, _ = grids(data, "", delimiter)
        except BadFile:
            continue
        for grid in sorted(tables, key=lambda g: g.hidden):
            for row in grid.rows[:HEADER_SEARCH]:
                saved = any(c.text for c in row.cells) and store.get(f"table:{_signature(row.cells)}")
                if saved:
                    places = _find(tables, saved["signature"])
                    sheet = places[0][0].sheet if len(places) == 1 else ""  # two such sheets: ask again
                    return replace(
                        Mapping(**saved),
                        sheet=sheet,
                        header_row=places[0][1].number,
                        delimiter=delimiter or saved["delimiter"],
                    )
    return None


# ---- Reading ----


def recognises(data: bytes, filename: str) -> bool:
    if data.startswith(b"PK"):
        return b"xl/" in data
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return True  # so that the clerk hears how to save an old .xls
    return filename.lower().endswith((".csv", ".tsv", ".txt")) and not data.lstrip().startswith(b"<")


def _line(row: Row, mapping: Mapping, iban_column: bool) -> Line:
    at = mapping.columns
    supplier, supplier_problem = cells.identifier(_cell(row, at["supplier"]), "supplier")
    reference, reference_problem = cells.identifier(_cell(row, at.get("reference")), "invoice number")
    amount, symbol, amount_problem = cells.amount(_cell(row, at["amount"]), mapping.decimal)
    day, date_problem = cells.day(_cell(row, at.get("date")), mapping.date_order)
    currency = _cell(row, at["currency"]).text.upper() if "currency" in at else mapping.currency
    problem = None
    if amount_problem:
        problem = "AM01" if amount_problem == "The amount is zero." else "AM12", amount_problem
    elif cells.currency_clash(symbol, currency):
        problem = "AM03", f"The amount is written in {symbol} but the currency is {currency or 'missing'}."
    elif not supplier or supplier_problem:
        problem = "AC01", supplier_problem or "There is no supplier on this row."
    elif reference_problem:
        problem = "NARR", reference_problem
    elif date_problem:
        problem = "DT01", date_problem
    settled = next((i for i, c in enumerate(row.cells) if i not in at.values() and _words(c.text) in SETTLED), None)
    if not problem and settled is not None:
        problem = (
            "NARR",
            f'Column {letter(settled)} says "{row.cells[settled].text}", so this row is not waiting for payment.',
        )
    is_iban = iban_column or values.iban_ok(values.normal_account(supplier))
    return Line(
        row=row.number,
        supplier_id=supplier,
        name=_cell(row, at.get("name")).text,
        reference=" ".join(reference.split()),
        amount_text=amount,
        currency=currency,
        supplier_is_iban=is_iban,
        date=day,
        problem=problem,
    )


def _is_total(row: Row, mapping: Mapping, sums: tuple) -> bool:
    """A labelled total, or a lone amount that equals the lines above it."""
    label = next((c for c in row.cells if c.text and TOTAL.fullmatch(c.text)), None)
    others = [_cell(row, mapping.columns.get(f)) for f in ("supplier", "name", "reference")]
    if any(c.text and c is not label for c in others):
        return False
    amount = cells.amount(_cell(row, mapping.columns["amount"]), mapping.decimal)[0]
    return bool(label) or (bool(amount) and Decimal(amount) in sums)


def read(data: bytes, filename: str, currency: str, mapping: Mapping | None = None) -> TableFile:
    """Read every payment line. Without a confirmed mapping that fits this file it raises NeedsMapping."""
    if mapping is None:
        raise NeedsMapping(look(data, filename))
    if not mapping.confirmed_by:
        raise ValueError("nobody confirmed this mapping")
    tables, _ = grids(data, mapping.encoding, mapping.delimiter)
    grid = next((g for g in tables if g.sheet == mapping.sheet), None)
    header = next((r for r in grid.rows if r.number == mapping.header_row), None) if grid else None
    if mapping.header_row is None:
        fits = grid and mapping.signature == hashlib.sha256(data).hexdigest()
    else:
        fits = header and _signature(header.cells) == mapping.signature
    if not fits:
        raise NeedsMapping(look(data, filename))
    still = look(data, filename, mapping)
    if still.questions:
        raise NeedsMapping(still)
    body = [r for r in grid.rows if not header or r.number > header.number]
    marks = cells.decimal_marks(_cell(r, mapping.columns["amount"]) for r in body)
    if marks and mapping.decimal not in marks:
        raise NeedsMapping(look(data, filename, replace(mapping, decimal="")))
    result = TableFile(grid.version, "")
    iban_column = bool(header) and "iban" in _words(_cell(header, mapping.columns["supplier"]).text).split()
    _read_rows(body, mapping, iban_column, result)
    if not result.lines:
        raise BadFile("The file holds no payments.", "AM18", version=grid.version)
    result.notes = _notes(tables, grid, header, body, mapping, result)
    return result


def _read_rows(body: list[Row], mapping: Mapping, iban_column: bool, result: TableFile) -> None:
    since, whole, count = Decimal(0), Decimal(0), 0  # amounts since the last subtotal, and in all
    for row in body:
        filled = [c for c in row.cells if c.text or c.damage]
        if not filled:
            continue
        if mapping.header_row is not None and _signature(row.cells) == mapping.signature:
            result.skipped.append((row.number, "the headers again"))
            continue
        if _is_total(row, mapping, (since, whole) if count > 1 else ()):
            claimed = cells.amount(_cell(row, mapping.columns["amount"]), mapping.decimal)[0]
            one_currency = len({x.currency for x in result.lines}) < 2
            if claimed and one_currency and Decimal(claimed) not in (since, whole):
                raise BadFile(
                    f"Row {row.number} says the total is {claimed} but the lines above add up to {whole}.",
                    "AM10",
                    version=result.version,
                )
            result.skipped.append((row.number, "a total"))
            since = Decimal(0)
            continue
        amount = _cell(row, mapping.columns["amount"])
        if len(filled) == 1 and not amount.text and not amount.damage:
            result.skipped.append((row.number, f'only the text "{filled[0].text[:40]}"'))
            continue
        if len(result.lines) >= MAX_LINES:
            raise BadFile(f"The file holds more than {MAX_LINES} payments.", "AM18", version=result.version)
        line = _line(row, mapping, iban_column)
        result.lines.append(line)
        value = Decimal(line.amount_text or 0)
        since, whole, count = since + value, whole + value, count + 1


def _notes(
    tables: list[Grid], grid: Grid, header: Row | None, body: list[Row], mapping: Mapping, result: TableFile
) -> list[str]:
    """Everything a clerk should know that does not stop payment."""

    def rows(found: Iterable[int]) -> str:
        numbers = list(found)
        return ", ".join(map(str, numbers[:10])) + (f" and {len(numbers) - 10} more" if len(numbers) > 10 else "")

    lines, notes = {x.row for x in result.lines}, []
    hidden = [r.number for r in body if r.hidden and r.number in lines]
    if hidden:
        notes.append(f"{len(hidden)} payment rows are hidden in the sheet but are read all the same: {rows(hidden)}.")
    for name, at in mapping.columns.items():
        if at in grid.hidden_columns:
            notes.append(f"The {name} column ({letter(at)}) is hidden in the sheet.")
    notes += [f"Row {number} is not a payment: {reason}." for number, reason in result.skipped[:20]]
    if len(result.skipped) > 20:
        notes.append(f"{len(result.skipped) - 20} more rows are not payments.")
    if header and any(c.text for r in grid.rows for c in r.cells if r.number < header.number):
        notes.append(f"Nothing above the header row {header.number} was read.")
    formulas = [r.number for r in body if r.number in lines and _cell(r, mapping.columns["amount"]).formula]
    if formulas:
        notes.append(f"Amounts that are formulas were read as last saved: rows {rows(formulas)}.")
    risky = [
        r.number
        for r in grid.rows
        if grid.version == "csv" and any(re.match(r"[=@]|[-+](?![\d.,]+$)", c.text) for c in r.cells)
    ]
    if risky:
        notes.append(f"Some cells would run as formulas in a spreadsheet program: rows {rows(risky)}.")
    others = [g.sheet for g in tables if g is not grid]
    if others:
        notes.append(f"Other sheets were not read: {', '.join(others)}.")
    return notes
