"""Reads CSV text into rows. It never guesses in silence: letters or separators that can be read in two ways become questions."""

import re

from . import BadFile
from .grid import MAX_COLUMNS, MAX_ROWS, Cell, Grid, Question, Row

OTHER_ENCODINGS = ("cp1252", "cp1250", "cp1251", "cp1254", "shift_jis", "gb18030")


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
        raise BadFile(
            "We cannot tell how the letters in this file are stored. Save it as CSV UTF-8.", "FF01", version="csv"
        )
    chosen = wanted if wanted in fits else fits[0]
    return data.decode(chosen), chosen, [] if wanted in fits else fits


def _split(text: str, delimiter: str) -> list[Row]:
    """Split CSV text into rows and remember where each row ends, so the writer can add cells and leave the rest alone."""
    d = re.escape(delimiter)
    token = re.compile(
        rf'(?:"(?P<quoted>(?:[^"]|"")*)"(?P<tail>[^{d}\r\n]*)|(?P<plain>[^{d}\r\n]*))(?P<stop>{d}|\r\n|\n|\r|\Z)'
    )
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


def csv_grids(data: bytes, encoding: str, delimiter: str) -> tuple[list[Grid], list[Question]]:
    text, encoding, encodings = _decode(data, encoding)
    questions = []
    if encodings:
        sample = next(line for line in text.splitlines() if not line.isascii())[:80]
        questions.append(
            Question(
                "encoding",
                f'The file is not UTF-8. Read as {encoding} a line says "{sample}". '
                "Choose the way in which every name looks right.",
                tuple(encodings),
            )
        )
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
        widths = [len(r.cells) for r in rows[1 if hint else 0 :] if any(c.text for c in r.cells)]
        # Reports have title and group lines with one cell; they do not say how wide the table is.
        common = max({w for w in widths if w > 1}, key=lambda w: (widths.count(w), w), default=0)
        if common or delimiter:
            options[d] = (widths.count(common) / max(len(widths), 1), common, rows)
    if not options:
        raise failure or BadFile("This text file has no columns that we can see.", "FF01", version="csv")
    best = max(options, key=lambda d: options[d][:2])
    rivals = [d for d in options if options[d][0] == options[best][0]]
    if len(rivals) > 1:
        questions.append(
            Question(
                "delimiter",
                "The columns can be split in more than one way. Choose the sign between them.",
                tuple(rivals),
            )
        )
    return [Grid("csv", options[best][2], encoding=encoding, delimiter=best, text=text)], questions
