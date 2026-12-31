"""Gives a payment list back as the same file with Status, Date and Receipt columns added.

In a CSV every original byte stays. In an .xlsx only the payment sheet changes, by adding cells.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

from . import BadFile
from .grid import Grid, letter
from .table import Mapping, grids
from .xlsx_grid import unpack

if TYPE_CHECKING:
    from .grid import Row

TITLES = ("Status", "Date", "Receipt")
LAST_COLUMN = 16384  # the widest sheet that spreadsheet programs open
RISKY = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")


@dataclass(frozen=True)
class Result:
    status: str
    date: str = ""
    receipt: str = ""


def _safe(text: str) -> str:
    """Text that no spreadsheet program will run as a formula."""
    text = "".join(c for c in text if c >= " " or c in "\t\n")
    return "'" + text if text.lstrip(" ").startswith(RISKY) else text


def write(data: bytes, mapping: Mapping, results: dict[int, Result]) -> bytes:
    """`results` maps a line's row number to what happened to it. The mapping is the one the file was read with."""
    tables, _ = grids(data, mapping.encoding, mapping.delimiter)
    grid = next((g for g in tables if g.sheet == mapping.sheet), None)
    if grid is None or set(results) - {r.number for r in grid.rows}:
        raise ValueError("these results do not belong to this file")
    header = next((r for r in grid.rows if r.number == mapping.header_row), None)
    taken = {c.text.casefold() for c in header.cells} if header else set()
    titles: Any = tuple(t if t.casefold() not in taken else f"Payment {t.lower()}" for t in TITLES)
    added = {row: (r.status, r.date, r.receipt) for row, r in results.items()}
    if header:
        added[header.number] = titles
    width = max(len(r.cells) for r in grid.rows)
    return _csv(data, grid, added, width) if grid.version == "csv" else _xlsx(data, grid, added, width, header)


def _csv(data: bytes, grid: Grid, added: dict, width: int) -> bytes:
    def quoted(value: Any) -> Any:
        value = _safe(value)
        return (
            '"' + value.replace('"', '""') + '"' if re.search(rf'["\r\n{re.escape(grid.delimiter)}]', value) else value
        )

    pieces, at = [], 0
    for row in grid.rows:
        if row.number in added:
            gap = [""] * (width - len(row.cells))  # a short row gets empty cells, so that ours stand below their titles
            pieces += [grid.text[at : row.end], *(grid.delimiter + v for v in [*gap, *map(quoted, added[row.number])])]
            at = row.end
    text = "".join(pieces) + grid.text[at:]
    mark = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}.get(grid.encoding, b"")  # utf-8-sig writes its own
    return mark + text.encode(grid.encoding)


def _xlsx(data: bytes, grid: Grid, added: dict, width: int, header: Row) -> bytes:
    if width + len(TITLES) > LAST_COLUMN:
        raise BadFile("There is no room for three more columns in this sheet.", "NARR", version="xlsx")
    parts = unpack(data)
    if any(name.startswith("_xmlsignatures/") for name in parts):
        raise BadFile(
            "This workbook carries a digital signature. Adding columns would break it.", "NARR", version="xlsx"
        )
    parts[grid.part] = _sheet(parts[grid.part], grid, added, width, header)
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(result, "w") as new:
        for info in old.infolist():
            new.writestr(info, parts[info.filename], compress_type=info.compress_type)
    return result.getvalue()


def _sheet(xml: bytes, grid: Grid, added: dict, width: int, header: Row) -> bytes:
    if re.match(rb"\s*<\?xml[^>]*encoding=[\"'](?!utf-?8)", xml, re.I) or xml.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise BadFile(
            "This workbook is stored in a way we cannot add to. Save it again as .xlsx.", "NARR", version="xlsx"
        )
    pieces, at = [], 0
    dimension = re.search(
        rb'(<(?:\w+:)?dimension\b[^>]*?\bref=")([A-Z]+\d+)(?::[A-Z]+(\d+))?(")', xml[: grid.rows[0].start]
    )
    if dimension:
        first, last = dimension[2].decode(), (dimension[3] or re.search(rb"\d+", dimension[2])[0]).decode()
        pieces += [xml[: dimension.start()], dimension[1], f"{first}:{letter(width + 2)}{last}".encode(), dimension[4]]
        at = dimension.end()
    for row in grid.rows:
        if row.number not in added:
            continue
        opening = xml[row.start : xml.index(b">", row.start) + 1]
        prefix = re.match(rb"<(\w+:)?", opening)[1] or b""
        style = _last_style(xml[row.start : row.end]) if row is header else b""
        pieces += [
            xml[at : row.start],
            re.sub(rb'\s+spans="[^"]*"', b"", opening),  # spans is only a hint and is now wrong
            xml[row.start + len(opening) : row.end],
        ]
        for place, value in enumerate(added[row.number]):
            if value:
                cell = f'<{{0}}c r="{letter(width + place)}{row.number}"{{1}} t="inlineStr"><{{0}}is><{{0}}t xml:space="preserve">'
                pieces += [
                    cell.format(prefix.decode(), style.decode()).encode(),
                    escape(_safe(value)).encode(),
                    "</{0}t></{0}is></{0}c>".format(prefix.decode()).encode(),
                ]
        at = row.end
    return b"".join(pieces) + xml[at:]


def _last_style(row: bytes) -> bytes:
    """The new titles look like the last title that is already there."""
    cells = re.findall(rb"<(?:\w+:)?c\b[^>]*>", row)
    style = cells and re.search(rb'\ss="\d+"', cells[-1])
    return style[0] if style else b""
