"""Reads the sheets of an .xlsx workbook into rows."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any
from xml.parsers import expat

from . import BadFile, xmlsafe
from .cells import SYMBOLS
from .grid import EMPTY, MAX_COLUMNS, MAX_ROWS, Cell, Grid, Row

if TYPE_CHECKING:
    from lxml import etree

MAX_UNPACKED = 60 * 1024 * 1024  # an .xlsx is a zip; this stops a small file from growing without end


def _position(ref: str) -> int:
    result = 0
    for c in re.match(r"[A-Z]*", ref)[0]:
        result = result * 26 + ord(c) - 64
    return result - 1


def unpack(data: bytes) -> dict[str, bytes]:
    """All parts of an .xlsx by name. Refuses files that are locked, broken or too large once unpacked."""

    def refuse(reason: str) -> Any:
        return BadFile(reason, "FF01", version="xlsx")

    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise refuse("This is an old .xls file or a workbook with a password. Save it as .xlsx without a password.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len({i.filename for i in infos}) != len(infos) or any(i.flag_bits & 1 for i in infos):
                raise refuse("This workbook is locked or damaged.")
            parts, left = {}, MAX_UNPACKED
            for info in infos:
                with z.open(info) as part:
                    parts[info.filename] = part.read(left + 1)
                left -= len(parts[info.filename])
                if left < 0:
                    raise refuse("This workbook is too large.")
    except BadFile:
        raise
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, EOFError, OSError, ValueError) as e:
        raise refuse("This is not a readable .xlsx file.") from e
    return parts


def _xml(parts: dict[str, bytes], name: str) -> etree._Element:
    try:
        return xmlsafe.read(parts[name])
    except KeyError:
        raise BadFile("This is not a complete .xlsx file.", "FF01", version="xlsx") from None
    except xmlsafe.BadXml as e:
        raise BadFile(f"A part of this workbook cannot be read: {e}", "FF01", version="xlsx") from None


def _relations(parts: dict[str, bytes], name: str) -> dict:
    """Relation id -> (type, target) for one part."""
    folder, file = posixpath.split(name)
    rels = f"{folder}/_rels/{file}.rels".lstrip("/")
    if rels not in parts:
        return {}
    return {
        r.get("Id"): (
            r.get("Type", "").rsplit("/", 1)[-1],
            posixpath.normpath(posixpath.join("/", folder, r.get("Target", ""))).lstrip("/"),
        )
        for r in _xml(parts, rels)
    }


def _rich_text(node: etree._Element) -> str:
    """Text of a shared or inline string, without the reading help that Japanese files carry."""
    text = "".join(t.text or "" for t in node.iterfind("{*}t")) + "".join(
        t.text or "" for t in node.iterfind("{*}r/{*}t")
    )
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), text)


@dataclass
class Style:
    kind: str = "plain"  # plain, date, padded or other
    before: str = ""  # text that the format puts before a padded number
    zeros: int = 0
    symbols: str = ""
    scaled: bool = False  # the format hides thousands


def _style(code_id: int, codes: dict) -> Style:
    if code_id in (*range(14, 18), 22, *range(27, 37), *range(50, 59)):
        return Style("date")
    if code_id in (0, 1, 3, 37, 38, 49):
        return Style()
    if code_id not in codes:
        return Style("other")
    code = codes[code_id].split(";")[0]
    symbols = "".join(re.findall(r"\[\$([^\]-]*)", code)) or "".join(c for c in code if c in SYMBOLS)
    bare = re.sub(r'"[^"]*"|\\.|_.|\*.|\[[^\]]*\]', "", code)
    if re.search(r"[dy]", bare, re.I):
        return Style("date")
    padded = re.fullmatch(r'((?:"[^"]*"|\\.|[-/ ])*)(0+)', code)
    if padded:
        before = re.sub(r'"([^"]*)"|\\(.)', lambda m: m[1] if m[1] is not None else m[2], padded[1])
        return Style("padded", before, len(padded[2]))
    kind = "plain" if bare.strip() in ("General", "#,##0", "#", "@") else "other"
    return Style(kind, symbols=symbols, scaled=bool(re.search(r"[0#],+(?:\.|$|[^0#,.])", bare)) or "%" in bare)


class _Sheet:
    """Pulls cells out of one sheet and notes the byte position where each row ends."""

    def __init__(self, data: bytes, strings: list, styles: list[Style], epoch: datetime) -> None:
        self.data, self.strings, self.styles, self.epoch = data, strings, styles, epoch
        self.rows, self.hidden_columns, self.last = [], set(), 0
        self.row: Row | None = None
        self.cell: Any = None
        self.into: Any = None
        self.parser = p = expat.ParserCreate()
        p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = self._start, self._end, self._chars
        p.StartDoctypeDeclHandler = self._doctype
        p.buffer_text = True
        try:
            p.Parse(data, True)
        except expat.ExpatError as e:
            raise BadFile("A sheet in this workbook is damaged.", "FF01", version="xlsx") from e

    def _doctype(self, *_: Any) -> None:
        raise BadFile("The workbook contains a DOCTYPE, which it never needs.", "FF01", version="xlsx")

    def _start(self, name: str, attrs: dict) -> None:
        name = name.rpartition(":")[2]
        if name == "col" and attrs.get("hidden") in ("1", "true"):
            self.hidden_columns.update(range(int(attrs["min"]) - 1, min(int(attrs["max"]), MAX_COLUMNS)))
        elif name == "row":
            self.last = int(attrs.get("r") or self.last + 1)
            self.row = Row(self.last, [], attrs.get("hidden") in ("1", "true"), start=self.parser.CurrentByteIndex)
        elif name == "c" and self.row is not None:
            at = _position(attrs["r"]) if "r" in attrs else len(self.row.cells)
            if at >= MAX_COLUMNS:
                raise BadFile(f"The table has more than {MAX_COLUMNS} columns.", "FF01", version="xlsx")
            self.cell = {"at": at, "t": attrs.get("t", "n"), "s": int(attrs.get("s", 0)), "v": "", "is": "", "f": None}
        elif self.cell is not None:
            if name == "f":
                self.cell["f"], self.into = "", "f"
            elif name == "rPh":
                self.into = "phonetic"
            elif name in ("v", "t") and self.into != "phonetic":
                self.into = "v" if name == "v" else "is"

    def _chars(self, text: str) -> None:
        if self.cell is not None and self.into in ("v", "is", "f"):
            self.cell[self.into] += text

    def _end(self, name: str) -> None:
        name = name.rpartition(":")[2]
        if name == "c" and self.cell is not None:
            cells = self.row.cells
            cells.extend([EMPTY] * (self.cell["at"] + 1 - len(cells)))
            cells[self.cell["at"]] = self._value(self.cell)
            self.cell = self.into = None
        elif name == "row" and self.row is not None:
            self.row.end = self.parser.CurrentByteIndex
            if any(c.text or c.formula for c in self.row.cells):  # people often format a million empty rows
                self.rows.append(self.row)
            self.row = None
            if len(self.rows) > MAX_ROWS:
                raise BadFile(f"The table has more than {MAX_ROWS} rows.", "FF01", version="xlsx")
        elif name in ("v", "t", "f", "rPh"):
            self.into = None

    def _value(self, c: dict) -> Cell:
        formula, raw = c["f"] is not None, c["v"].strip()
        if c["t"] == "inlineStr":
            return Cell(c["is"].strip(), formula=formula)
        if not raw:
            return Cell(
                damage="its formula has no saved result. Open the file, save it and send it again" if formula else "",
                formula=formula,
            )
        if c["t"] == "s":
            return Cell(self.strings[int(raw)].strip(), formula=formula)
        if c["t"] in ("str", "d"):
            return Cell(raw, formula=formula)
        if c["t"] in ("e", "b"):
            return Cell(raw, damage=f"it shows {raw}" if c["t"] == "e" else "it holds yes or no", formula=formula)
        return self._number(raw, self.styles[c["s"]] if c["s"] < len(self.styles) else Style("other"), formula)

    def _number(self, raw: str, style: Style, formula: bool) -> Cell:
        try:
            # Spreadsheets keep 15 digits. Beyond them is noise of binary numbers, such as 0.30000000000000004.
            value = Decimal(format(float(raw), ".15g"))
        except (ValueError, InvalidOperation):
            return Cell(raw, damage="its number is damaged", formula=formula)
        if not value.is_finite():
            return Cell(raw, damage="its number is damaged", formula=formula)
        text = format(value, "f")
        text = text.rstrip("0").rstrip(".") if "." in text else text
        cell = Cell(text, number=value, formula=formula, symbols=style.symbols)
        if style.kind == "date":
            try:
                cell.day = (self.epoch + timedelta(days=float(value))).date()
                cell.text = cell.day.isoformat()
            except OverflowError:
                cell.damage = "its date is damaged"
        elif style.kind == "padded":
            if value == value.to_integral_value() and value >= 0:
                cell.text = style.before + str(int(value)).zfill(style.zeros)
        elif style.scaled:
            cell.damage = f"its format hides digits: the sheet holds {text}"
        elif style.kind == "other":
            cell.symbols = style.symbols + "?"  # fine for an amount, not for an invoice number
        return cell


def xlsx_grids(data: bytes) -> list[Grid]:
    parts = unpack(data)
    book = next((t for kind, t in _relations(parts, "").values() if kind == "officeDocument"), "xl/workbook.xml")
    root, relations = _xml(parts, book), _relations(parts, book)
    by_kind = {kind: target for kind, target in relations.values()}
    strings = [_rich_text(si) for si in _xml(parts, by_kind["sharedStrings"])] if "sharedStrings" in by_kind else []
    styles = [Style()]
    if "styles" in by_kind:
        sheet = _xml(parts, by_kind["styles"])
        codes = {int(n.get("numFmtId")): n.get("formatCode", "") for n in sheet.iterfind("{*}numFmts/{*}numFmt")}
        styles = [_style(int(x.get("numFmtId", 0)), codes) for x in sheet.iterfind("{*}cellXfs/{*}xf")] or styles
    settings = root.find("{*}workbookPr")
    old_mac = settings is not None and settings.get("date1904") in ("1", "true")
    grids = []
    for sheet in root.iterfind("{*}sheets/{*}sheet"):
        relation = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), "")
        kind, target = relations.get(relation, ("", ""))
        if kind != "worksheet" or target not in parts:
            continue
        read = _Sheet(parts[target], strings, styles, datetime(1904, 1, 1) if old_mac else datetime(1899, 12, 30))
        if any(c.text or c.formula for r in read.rows for c in r.cells):
            grids.append(
                Grid(
                    "xlsx",
                    read.rows,
                    sheet.get("name", ""),
                    sheet.get("state", "visible") != "visible",
                    read.hidden_columns,
                    part=target,
                )
            )
    if not grids:
        raise BadFile("Every sheet in this workbook is empty.", "AM18", version="xlsx")
    return grids
