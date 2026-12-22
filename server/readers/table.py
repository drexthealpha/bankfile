"""Reads payment lists kept as CSV or .xlsx, with any column order and any header names.

A table does not say which column is the invoice number or whether 1.234 is one or a thousand. So the reader never decides
that alone. `look` shows what is in the file and suggests, a person confirms a `Mapping`, `remember` keeps it under the
file's header row, and `read` refuses with `NeedsMapping` as long as anything is open.
"""
import hashlib
import io
import posixpath
import re
import unicodedata
import zipfile
import zlib
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from xml.parsers import expat

from bankfile import rules

from . import BadFile, Line, PaymentFile, xmlsafe

MAX_LINES = 5000
MAX_ROWS = 100_000               # blank ones included
MAX_COLUMNS = 300
MAX_UNPACKED = 60 * 1024 * 1024  # an .xlsx is a zip; this stops a small file from growing without end
HEADER_SEARCH = 40               # rows at the top in which we look for the header row
FIELDS = ("supplier", "name", "reference", "amount", "currency", "date")
REQUIRED = ("supplier", "amount")

# Header words that suggest a field, best first. Only suggestions: a person confirms them.
WORDS = {
    "supplier": (("iban", "creditor iban", "creditor account iban", "beneficiary iban", "supplier iban", "account number",
                  "beneficiary account number", "bank account number",
                  "bank account", "kontonummer", "rekeningnummer"),
                 ("supplier id", "vendor id", "supplier code", "vendor code", "supplier no", "vendor no", "supplier number",
                  "vendor number", "payee id", "recipient id", "beneficiary id", "wallet address", "receiver", "address",
                  "email", "recipient email", "contact email", "phone", "lieferantennummer", "code fournisseur")),
    "name": (("supplier name", "vendor name", "payee name", "beneficiary name", "creditor name", "recipient name",
              "supplier", "vendor", "payee", "beneficiary", "recipient", "contact name", "name", "lieferant", "fournisseur",
              "proveedor", "empfanger", "crediteur"),),
    "reference": (("invoice number", "invoice no", "invoice ref", "invoice reference", "invoice", "invoice bill number", "bill number", "bill no",
                   "supplier invoice number", "rechnungsnummer", "numero facture", "numero de facture", "factura",
                   "factuurnummer"),
                  ("reference", "reference number", "payment reference", "remittance information", "remittance", "document number",
                   "verwendungszweck", "ref")),
    "amount": (("amount", "payment amount", "payout amount", "amount paid", "amount to pay", "invoice amount", "betrag", "montant", "importe",
                "bedrag", "importo", "valor"), ("total", "open balance", "amount due")),
    "currency": (("currency", "currency code", "ccy", "payment currency", "payout currency", "wahrung", "devise", "moneda", "valuta"),),
    "date": (("payment date", "execution date", "requested execution date", "date paid", "paid at", "pay date"),
             ("date", "datum", "fecha", "data"), ("due date", "due at")),
}
TOTAL = re.compile(r"(?:(?:grand|sub|net|page|batch|report)[ -]?)?(?:totals?|totaux|summe|gesamt|gesamtsumme|totale|totaal|sum)"
                   r"(?: (?:for|amount|general|payments?|to pay)\b.*)?[:.]?", re.I)
# A row that says this about itself is not waiting for payment.
SETTLED = {"paid", "void", "voided", "cancelled", "canceled", "rejected", "draft", "deleted", "income", "received", "bezahlt",
           "storniert", "entwurf", "paye", "annule", "pagado", "anulado", "betaald", "pagato"}
SYMBOLS = {"€": {"EUR"}, "£": {"GBP", "EGP", "LBP", "SYP"}, "₹": {"INR"}, "₦": {"NGN"}, "₺": {"TRY"}, "₴": {"UAH"},
           "¥": {"JPY", "CNY"}, "$": None}  # None: many countries write $, it only rules out the others in this table
AMOUNT = re.compile(r"(?P<open>\()?(?P<a>[-+−]?)(?P<c1>[A-Z]{3}|[^\w\s.,'’()+−-])?(?P<b>[-+−]?)(?P<n>[0-9][0-9.,'’]*|[.,][0-9]+)"
                    r"(?P<c2>[A-Z]{3}|[^\w\s.,'’()+−-])?(?P<z>[-−]|CR)?(?P<close>\))?")
OTHER_ENCODINGS = ("cp1252", "cp1250", "cp1251", "cp1254", "shift_jis", "gb18030")


class NeedsMapping(BadFile):
    """Not a bad file: a person must first confirm what the columns mean. `look` holds what to show and what to ask."""

    def __init__(self, look):
        super().__init__("Tell us what the columns mean first. " + " ".join(q.text for q in look.questions), "NARR", "",
                         look.version)
        self.look = look


@dataclass(frozen=True)
class Mapping:
    """What a person confirmed about a table. Positions are counted from 0, rows from 1."""
    columns: dict               # field of FIELDS -> column position
    header_row: int | None      # None when the file has no header row
    confirmed_by: str
    signature: str = ""         # of the header row, or of the whole file when there is no header row
    sheet: str = ""             # empty for CSV
    currency: str = ""          # for every line, only when no column holds it
    decimal: str = ""           # "." or ",", needed when amounts are written as text
    date_order: str = ""        # "dmy" or "mdy", needed when dates are written like 03/04/2026
    encoding: str = ""          # needed when a CSV is not UTF-8
    delimiter: str = ""         # needed when a CSV can be split in two ways


@dataclass(frozen=True)
class Question:
    about: str                  # the Mapping field, or the column field, that is still open
    text: str
    choices: tuple = ()


@dataclass
class Look:
    """What a person needs to see to confirm a mapping."""
    version: str
    sheets: list                # names of the sheets with something in them, hidden ones marked in `notes`
    sheet: str
    header_row: int | None
    headers: list               # (position, letter, header text, first values below it)
    suggested: dict             # field -> column position; a field with no or several candidates is left out
    questions: list
    notes: list


@dataclass
class TableFile(PaymentFile):
    skipped: list = field(default_factory=list)  # (row, reason) for every row with content that is not a payment


@dataclass
class Cell:
    text: str = ""              # as the person sees it
    number: Decimal | None = None  # when the sheet stores a real number
    day: date | None = None     # when the sheet stores a real date
    damage: str = ""            # why this cell cannot be trusted
    formula: bool = False
    symbols: str = ""           # currency text that the number format adds


@dataclass
class Row:
    number: int                 # as shown by a spreadsheet program
    cells: list
    hidden: bool = False
    end: int = 0                # where the writer adds cells: characters in a CSV, bytes in a sheet
    start: int = 0


@dataclass
class Grid:
    version: str
    rows: list
    sheet: str = ""
    hidden: bool = False
    hidden_columns: set = field(default_factory=set)
    encoding: str = ""
    delimiter: str = ""
    part: str = ""              # name of the sheet's file inside the .xlsx
    text: str = ""              # decoded CSV


EMPTY = Cell()


def letter(position: int) -> str:
    """0 -> A, 26 -> AA."""
    name, position = "", position + 1
    while position:
        position, rest = divmod(position - 1, 26)
        name = chr(65 + rest) + name
    return name


def _position(ref: str) -> int:
    result = 0
    for c in re.match(r"[A-Z]*", ref)[0]:
        result = result * 26 + ord(c) - 64
    return result - 1


def _words(text: str) -> str:
    """Header text for comparing: no case, accents, punctuation or camelCase."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text.partition("(")[0].strip() or text)  # "Amount (required)" is Amount
    text = re.sub(r"['’]s\b", "", text)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", text.replace("_", " ").casefold()))


def _signature(cells: list) -> str:
    """Fingerprint of a header row. The order counts, so a moved column asks for a new confirmation."""
    names = [" ".join(c.text.split()).casefold() for c in cells]
    while names and not names[-1]:
        names.pop()
    digest = hashlib.sha256()
    for name in names:
        digest.update(len(name.encode()).to_bytes(4, "big") + name.encode())
    return digest.hexdigest()


# ---- CSV ----

def _decode(data: bytes, wanted: str) -> tuple[str, str, list]:
    """(text, encoding, encodings to choose from). The list is empty when the bytes leave no doubt."""
    for mark, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if data.startswith(mark):
            try:
                return data.decode(name).removeprefix("\ufeff"), name, []
            except UnicodeDecodeError:
                raise BadFile("The text in this file is damaged.", "FF01", version="csv") from None
    if b"\0" in data:
        raise BadFile("This is not a text file.", "FF01", version="csv")
    try:
        return data.decode("utf-8"), "utf-8", []
    except UnicodeDecodeError:
        pass
    fits = []
    for name in OTHER_ENCODINGS:
        try:
            if data.decode(name).encode(name) == data:
                fits.append(name)
        except UnicodeError:
            continue
    if not fits:
        raise BadFile("We cannot tell how the letters in this file are stored. Save it as CSV UTF-8.", "FF01", version="csv")
    chosen = wanted if wanted in fits else fits[0]
    return data.decode(chosen), chosen, [] if wanted in fits else fits


def _split(text: str, delimiter: str) -> list[Row]:
    """Split CSV text into rows and remember where each row ends, so the writer can add cells and leave the rest alone."""
    d = re.escape(delimiter)
    token = re.compile(rf'(?:"(?P<quoted>(?:[^"]|"")*)"(?P<tail>[^{d}\r\n]*)|(?P<plain>[^{d}\r\n]*))(?P<stop>{d}|\r\n|\n|\r|\Z)')
    rows, cells, at, start = [], [], 0, 0
    while at < len(text) or cells:
        m = token.match(text, at)
        if not m:
            raise BadFile(f"Row {len(rows) + 1} opens a quotation mark that is never closed.", "FF01", version="csv")
        value = m["plain"] if m["quoted"] is None else m["quoted"].replace('""', '"') + m["tail"]
        if m["plain"] is not None and m["plain"].startswith('"'):
            raise BadFile(f"Row {len(rows) + 1} opens a quotation mark that is never closed.", "FF01", version="csv")
        cells.append(_csv_cell(value))
        if len(cells) > MAX_COLUMNS:
            raise BadFile(f"The table has more than {MAX_COLUMNS} columns.", "FF01", version="csv")
        at = m.end()
        if m["stop"] == delimiter:
            continue
        rows.append(Row(len(rows) + 1, cells, end=m.start("stop"), start=start))
        cells, start = [], at
        if len(rows) > MAX_ROWS:
            raise BadFile(f"The table has more than {MAX_ROWS} rows.", "FF01", version="csv")
    return rows


def _csv_cell(value: str) -> Cell:
    text = value.strip()
    wrapped = re.fullmatch(r'="([^"]*)"', text)  # a common way to keep leading zeros in a CSV
    if wrapped:
        return Cell(wrapped[1].strip())
    if text.startswith("="):
        return Cell(text, damage="it holds a formula, and a CSV has no saved result for it", formula=True)
    return Cell(text)


def _csv_grids(data: bytes, encoding: str, delimiter: str) -> tuple[list[Grid], list[Question]]:
    text, encoding, encodings = _decode(data, encoding)
    questions = []
    if encodings:
        sample = next(line for line in text.splitlines() if not line.isascii())[:80]
        questions.append(Question("encoding", f'The file is not UTF-8. Read as {encoding} a line says "{sample}". '
                                  "Choose the way in which every name looks right.", tuple(encodings)))
    hint = re.match(r"sep=(.)\r?\n", text)
    if hint:
        delimiter = hint[1]
    options, failure = {}, None
    for d in (delimiter,) if delimiter else ",;\t|":
        try:
            rows = _split(text, d)
        except BadFile as e:
            failure = failure or e
            continue
        widths = [len(r.cells) for r in rows[1 if hint else 0:] if any(c.text for c in r.cells)]
        # Reports have title and group lines with one cell; they do not say how wide the table is.
        common = max({w for w in widths if w > 1}, key=lambda w: (widths.count(w), w), default=0)
        if common or delimiter:
            options[d] = (widths.count(common) / max(len(widths), 1), common, rows)
    if not options:
        raise failure or BadFile("This text file has no columns that we can see.", "FF01", version="csv")
    best = max(options, key=lambda d: options[d][:2])
    rivals = [d for d in options if options[d][0] == options[best][0]]
    if len(rivals) > 1:
        questions.append(Question("delimiter", "The columns can be split in more than one way. Choose the sign between them.",
                                  tuple(rivals)))
    return [Grid("csv", options[best][2], encoding=encoding, delimiter=best, text=text)], questions


# ---- .xlsx ----

def unpack(data: bytes) -> dict[str, bytes]:
    """All parts of an .xlsx by name. Refuses files that are locked, broken or too large once unpacked."""
    def refuse(reason):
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


def _xml(parts, name):
    try:
        return xmlsafe.read(parts[name])
    except KeyError:
        raise BadFile("This is not a complete .xlsx file.", "FF01", version="xlsx") from None
    except xmlsafe.BadXml as e:
        raise BadFile(f"A part of this workbook cannot be read: {e}", "FF01", version="xlsx") from None


def _relations(parts, name):
    """Relation id -> (type, target) for one part."""
    folder, file = posixpath.split(name)
    rels = f"{folder}/_rels/{file}.rels".lstrip("/")
    if rels not in parts:
        return {}
    return {r.get("Id"): (r.get("Type", "").rsplit("/", 1)[-1],
                          posixpath.normpath(posixpath.join("/", folder, r.get("Target", ""))).lstrip("/"))
            for r in _xml(parts, rels)}


def _rich_text(node) -> str:
    """Text of a shared or inline string, without the reading help that Japanese files carry."""
    text = "".join(t.text or "" for t in node.iterfind("{*}t")) + "".join(t.text or "" for t in node.iterfind("{*}r/{*}t"))
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), text)


@dataclass
class Style:
    kind: str = "plain"         # plain, date, padded or other
    before: str = ""            # text that the format puts before a padded number
    zeros: int = 0
    symbols: str = ""
    scaled: bool = False        # the format hides thousands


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

    def __init__(self, data, strings, styles, epoch):
        self.data, self.strings, self.styles, self.epoch = data, strings, styles, epoch
        self.rows, self.hidden_columns, self.last = [], set(), 0
        self.row = self.cell = self.into = None
        self.parser = p = expat.ParserCreate()
        p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = self._start, self._end, self._chars
        p.StartDoctypeDeclHandler = self._doctype
        p.buffer_text = True
        try:
            p.Parse(data, True)
        except expat.ExpatError as e:
            raise BadFile("A sheet in this workbook is damaged.", "FF01", version="xlsx") from e

    def _doctype(self, *_):
        raise BadFile("The workbook contains a DOCTYPE, which it never needs.", "FF01", version="xlsx")

    def _start(self, name, attrs):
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

    def _chars(self, text):
        if self.cell is not None and self.into in ("v", "is", "f"):
            self.cell[self.into] += text

    def _end(self, name):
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

    def _value(self, c) -> Cell:
        formula, raw = c["f"] is not None, c["v"].strip()
        if c["t"] == "inlineStr":
            return Cell(c["is"].strip(), formula=formula)
        if not raw:
            return Cell(damage="its formula has no saved result. Open the file, save it and send it again" if formula else "",
                        formula=formula)
        if c["t"] == "s":
            return Cell(self.strings[int(raw)].strip(), formula=formula)
        if c["t"] in ("str", "d"):
            return Cell(raw, formula=formula)
        if c["t"] in ("e", "b"):
            return Cell(raw, damage=f"it shows {raw}" if c["t"] == "e" else "it holds yes or no", formula=formula)
        return self._number(raw, self.styles[c["s"]] if c["s"] < len(self.styles) else Style("other"), formula)

    def _number(self, raw, style, formula) -> Cell:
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


def _xlsx_grids(data: bytes) -> list[Grid]:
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
            grids.append(Grid("xlsx", read.rows, sheet.get("name", ""), sheet.get("state", "visible") != "visible",
                              read.hidden_columns, part=target))
    if not grids:
        raise BadFile("Every sheet in this workbook is empty.", "AM18", version="xlsx")
    return grids


def grids(data: bytes, encoding: str = "", delimiter: str = "") -> tuple[list[Grid], list[Question]]:
    """Every table in the file, and the questions that must be answered before its text can be trusted."""
    if len(data) > xmlsafe.MAX_BYTES:
        raise BadFile(f"The file is larger than {xmlsafe.MAX_BYTES // 1024 // 1024} MB.", "FF01")
    if data.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
        try:
            return _xlsx_grids(data), []
        except BadFile:
            raise
        except (ValueError, IndexError, KeyError, TypeError) as e:  # a number or a place that makes no sense
            raise BadFile("This workbook is damaged.", "FF01", version="xlsx") from e
    if not data.strip():
        raise BadFile("The file is empty.", "FF01", version="csv")
    return _csv_grids(data, encoding, delimiter)


# ---- Amounts and dates ----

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


def _parse_amount(text: str):
    """(digits with marks, currency text, negative) or None when the text is not an amount."""
    m = AMOUNT.fullmatch("".join(text.replace("−", "-").split()))
    if not m or bool(m["open"]) != bool(m["close"]) or (m["c1"] and m["c2"]):
        return None
    return m["n"], m["c1"] or m["c2"] or "", bool(m["open"] or m["z"] or "-" in m["a"] + m["b"])


def _decimal_marks(cells) -> set[str]:
    """Decimal marks under which every amount written as text makes sense. Empty when there is no text amount."""
    marks, seen = {".", ","}, False
    for cell in cells:
        parsed = None if cell.number is not None or cell.damage else _parse_amount(cell.text)
        if parsed and re.search(r"[.,]", parsed[0]):
            seen = True
            marks &= {m for m in ".," if _plain_number(parsed[0], m)}
    return (marks or {".", ","}) if seen else set()  # a mixed file: a person chooses, the lines that do not fit are held


def _day(cell: Cell, order: str) -> tuple[str, str]:
    """(YYYY-MM-DD, problem)."""
    if cell.day:
        return cell.day.isoformat(), ""
    if not cell.text:
        return "", ""
    text = re.sub(r"[T ]\d{1,2}:\d{2}.*$", "", cell.text)
    for form in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y"):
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


# ---- Looking and confirming ----

def _guess_header(rows: list[Row]) -> int | None:
    """Position of the row that looks most like headers, or None. Only a suggestion."""
    known = {w for tiers in WORDS.values() for tier in tiers for w in tier}
    best = (0, None)
    for at, row in enumerate(rows[:HEADER_SEARCH]):
        filled = [c for c in row.cells if c.text]
        if len(filled) < 2 or any(c.number is not None or _parse_amount(c.text) or "@" in c.text for c in filled):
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


def _cell(row: Row, at) -> Cell:
    return row.cells[at] if at is not None and at < len(row.cells) else EMPTY


def _find(tables: list[Grid], signature: str) -> list[tuple[Grid, Row]]:
    """Tables with this header row, visible ones first."""
    found = []
    for grid in tables:
        row = next((r for r in grid.rows[:HEADER_SEARCH] if any(c.text for c in r.cells) and _signature(r.cells) == signature), None)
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
        questions.append(Question("sheet", "The workbook has more than one sheet with data. Choose the one with the payments.",
                                  tuple(g.sheet for g in shown)))
    notes = [f'The sheet "{g.sheet}" is hidden.' for g in tables if g.hidden]
    if mapping:
        header = next((r for r in grid.rows if r.number == mapping.header_row), None)
    else:
        at = _guess_header(grid.rows)
        header = None if at is None else grid.rows[at]
    body = [r for r in grid.rows if any(c.text for c in r.cells) and (not header or r.number > header.number)]
    width = max((len(r.cells) for r in ([header] if header else []) + body), default=0)
    headers = [(i, letter(i), _cell(header, i).text if header else "", [_cell(r, i).text for r in body[:3]]) for i in range(width)]
    suggested = dict(given.columns) or _suggest(header.cells if header else [])
    if not header and not mapping:
        notes.append("We found no header row, so this mapping holds for this file only.")
    for name in REQUIRED:
        if name not in given.columns:
            questions.append(Question(name, f"Confirm which column holds the {name}.", tuple(range(width))))
    if "currency" not in given.columns and not given.currency:
        questions.append(Question("currency", "Confirm the currency column, or one currency for every line.", tuple(range(width))))
    amount, when = suggested.get("amount"), suggested.get("date")
    if amount is not None and not given.decimal:
        marks = _decimal_marks(_cell(r, amount) for r in body)
        if marks:
            sample = next(c.text for r in body if re.search(r"[.,]", (c := _cell(r, amount)).text) and _parse_amount(c.text))
            questions.append(Question("decimal", f"Is the decimal mark in {sample} a point or a comma?", tuple(sorted(marks))))
    if when is not None and not given.date_order and any(
            not _cell(r, when).day and re.match(r"\d{1,2}([/.-])\d{1,2}\1\d{4}", _cell(r, when).text) for r in body):
        questions.append(Question("date_order", "Do the dates start with the day or with the month?", ("dmy", "mdy")))
    return Look(grid.version, [g.sheet for g in tables if g.sheet], grid.sheet, header.number if header else None, headers,
                suggested, questions, notes)


def layout(data: bytes, sheet: str = "", encoding: str = "", delimiter: str = "") -> Look:
    """`look` for another sheet, letter set or separator than the one we would choose."""
    tables, _ = grids(data, encoding, delimiter)
    shown = [g for g in tables if not g.hidden] or tables
    grid = next((g for g in tables if g.sheet == sheet), shown[0])
    at = _guess_header(grid.rows)
    return look(data, "", Mapping({}, None if at is None else grid.rows[at].number, "", sheet=grid.sheet if sheet else "",
                                  encoding=encoding, delimiter=delimiter))


def confirm(data: bytes, columns: dict, who: str, header_row: int | None, **answers) -> Mapping:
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


def remember(store, mapping: Mapping):
    """Keep a confirmed mapping. `store` has put(name, value) and get(name). A file without headers is never remembered."""
    if mapping.header_row is not None:
        store.put(f"table:{mapping.signature}", asdict(mapping))


def recall(store, data: bytes) -> Mapping | None:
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
                    return replace(Mapping(**saved), sheet=sheet, header_row=places[0][1].number,
                                   delimiter=delimiter or saved["delimiter"])
    return None


# ---- Reading ----

def recognises(data: bytes, filename: str) -> bool:
    if data.startswith(b"PK"):
        return b"xl/" in data
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return True  # so that the clerk hears how to save an old .xls
    return filename.lower().endswith((".csv", ".tsv", ".txt")) and not data.lstrip().startswith(b"<")


def _identifier(cell: Cell, what: str) -> tuple[str, str]:
    """(text, problem) for an account, code or invoice number, where one changed character matters."""
    text = cell.text.removeprefix("'")
    if cell.damage:
        return text, f"The {what} cannot be used: {cell.damage}."
    if cell.day:
        return text, f"The spreadsheet turned the {what} into a date ({text}). Type it as text."
    if cell.number is not None and (abs(cell.number) >= 10 ** 15 or cell.number != cell.number.to_integral_value()):
        return text, f"The spreadsheet stored the {what} as a number and may have lost digits. Type it as text."
    if cell.symbols:
        return text, f"The {what} is a number with a special format, so we cannot tell what you see. Type it as text."
    if cell.number is None and re.fullmatch(r"\d(?:[.,]\d+)?E\+\d+", text, re.I):
        return text, f"The {what} {text} has lost digits in a spreadsheet. Type it as text."
    return text, ""


def _amount(cell: Cell, decimal: str) -> tuple[str, str, str]:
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
        parsed = _parse_amount(cell.text)
        text = parsed and _plain_number(parsed[0], decimal or ".")
        if not text:
            return "", "", f"The amount {cell.text} is not a plain amount."
        symbol, negative = parsed[1], parsed[2]
    if negative:
        return f"-{text}", symbol, f"The amount {cell.text} is below zero. A credit note cannot be paid."
    if rules.to_cents(text) is None:
        return text, symbol, f"The amount {text} has more than two decimals or is too large."
    return text, symbol, "" if rules.to_cents(text) else "The amount is zero."


def _currency_clash(symbol: str, currency: str) -> bool:
    if not symbol or symbol == currency:
        return False
    if symbol[-1] in SYMBOLS:  # also US$ and the like
        allowed = SYMBOLS[symbol[-1]]
        return currency not in allowed if allowed else any(currency in (s or ()) for s in SYMBOLS.values())
    return True


def _line(row: Row, mapping: Mapping, iban_column: bool) -> Line:
    at = mapping.columns
    supplier, supplier_problem = _identifier(_cell(row, at["supplier"]), "supplier")
    reference, reference_problem = _identifier(_cell(row, at.get("reference")), "invoice number")
    amount, symbol, amount_problem = _amount(_cell(row, at["amount"]), mapping.decimal)
    day, date_problem = _day(_cell(row, at.get("date")), mapping.date_order)
    currency = _cell(row, at["currency"]).text.upper() if "currency" in at else mapping.currency
    problem = None
    if amount_problem:
        problem = "AM01" if amount_problem == "The amount is zero." else "AM12", amount_problem
    elif _currency_clash(symbol, currency):
        problem = "AM03", f"The amount is written in {symbol} but the currency is {currency or 'missing'}."
    elif not supplier or supplier_problem:
        problem = "AC01", supplier_problem or "There is no supplier on this row."
    elif reference_problem:
        problem = "NARR", reference_problem
    elif date_problem:
        problem = "DT01", date_problem
    settled = next((i for i, c in enumerate(row.cells) if i not in at.values() and _words(c.text) in SETTLED), None)
    if not problem and settled is not None:
        problem = "NARR", f'Column {letter(settled)} says "{row.cells[settled].text}", so this row is not waiting for payment.'
    is_iban = iban_column or rules.iban_ok(rules.normal_account(supplier))
    return Line(row=row.number, supplier_id=supplier, name=_cell(row, at.get("name")).text, reference=" ".join(reference.split()),
                amount_text=amount, currency=currency, supplier_is_iban=is_iban, date=day, problem=problem)


def _is_total(row: Row, mapping: Mapping, sums: tuple) -> bool:
    """A labelled total, or a lone amount that equals the lines above it."""
    label = next((c for c in row.cells if c.text and TOTAL.fullmatch(c.text)), None)
    others = [_cell(row, mapping.columns.get(f)) for f in ("supplier", "name", "reference")]
    if any(c.text and c is not label for c in others):
        return False
    amount = _amount(_cell(row, mapping.columns["amount"]), mapping.decimal)[0]
    return bool(label) or (bool(amount) and Decimal(amount) in sums)


def read(data: bytes, filename: str, currency: str, mapping: Mapping | None = None) -> TableFile:
    """Read every payment line. Without a confirmed mapping that fits this file it raises NeedsMapping."""
    if mapping is None:
        raise NeedsMapping(look(data, filename))
    if not mapping.confirmed_by:
        raise ValueError("nobody confirmed this mapping")
    tables, _ = grids(data, mapping.encoding, mapping.delimiter)
    grid = next((g for g in tables if g.sheet == mapping.sheet), None)
    header = grid and next((r for r in grid.rows if r.number == mapping.header_row), None)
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
    marks = _decimal_marks(_cell(r, mapping.columns["amount"]) for r in body)
    if marks and mapping.decimal not in marks:
        raise NeedsMapping(look(data, filename, replace(mapping, decimal="")))
    result = TableFile(grid.version, "")
    iban_column = bool(header) and "iban" in _words(_cell(header, mapping.columns["supplier"]).text).split()
    _read_rows(body, mapping, iban_column, result)
    if not result.lines:
        raise BadFile("The file holds no payments.", "AM18", version=grid.version)
    result.notes = _notes(tables, grid, header, body, mapping, result)
    return result


def _read_rows(body, mapping, iban_column, result):
    since, whole, count = Decimal(0), Decimal(0), 0  # amounts since the last subtotal, and in all
    for row in body:
        filled = [c for c in row.cells if c.text or c.damage]
        if not filled:
            continue
        if mapping.header_row is not None and _signature(row.cells) == mapping.signature:
            result.skipped.append((row.number, "the headers again"))
            continue
        if _is_total(row, mapping, (since, whole) if count > 1 else ()):
            claimed = _amount(_cell(row, mapping.columns["amount"]), mapping.decimal)[0]
            one_currency = len({x.currency for x in result.lines}) < 2
            if claimed and one_currency and Decimal(claimed) not in (since, whole):
                raise BadFile(f"Row {row.number} says the total is {claimed} but the lines above add up to {whole}.", "AM10",
                              version=result.version)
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


def _notes(tables, grid, header, body, mapping, result) -> list[str]:
    """Everything a clerk should know that does not stop payment."""
    def rows(numbers):
        numbers = list(numbers)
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
    risky = [r.number for r in grid.rows if grid.version == "csv" and any(re.match(r"[=@]|[-+](?![\d.,]+$)", c.text) for c in r.cells)]
    if risky:
        notes.append(f"Some cells would run as formulas in a spreadsheet program: rows {rows(risky)}.")
    others = [g.sheet for g in tables if g is not grid]
    if others:
        notes.append(f"Other sheets were not read: {', '.join(others)}.")
    return notes
