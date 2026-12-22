"""Payment lists as CSV and .xlsx: confirmed columns, awkward cells, and the same file back with three more columns."""

import io
import zipfile
from decimal import Decimal

import pytest
from helpers import BOLT, STEEL, pain

import bankfiles
from bankfile import rules
from bankfiles import BadFile, table, table_writer, xlsx_grid
from bankfiles.table import NeedsMapping
from bankfiles.table_writer import Result

HEAD = "Supplier,IBAN,Invoice,Amount,Currency,Due"
COLUMNS = {"name": 0, "supplier": 1, "reference": 2, "amount": 3, "currency": 4}
CONTENT = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def csv(*rows, head=HEAD, end="\r\n"):
    return end.join([head, *rows, ""]).encode()


def xlsx(rows, extra="", formats=(), sheets=None, prefix=""):
    """rows: list of rows; a row is a list of cell XML strings made by the helpers below, or a (row attributes, cells) pair."""
    p = prefix and prefix + ":"
    body = ""
    for n, row in enumerate(rows, 1):
        attributes, cells = row if isinstance(row, tuple) else ("", row)
        inner = "".join(c.format(ref=table.letter(i) + str(n), p=p) for i, c in enumerate(cells) if c)
        body += f'<{p}row r="{n}" {attributes}>{inner}</{p}row>'
    ns = f'xmlns{":" + prefix if prefix else ""}="{MAIN}"'
    sheet = (
        f'<?xml version="1.0" encoding="UTF-8"?><{p}worksheet {ns}><{p}dimension ref="A1:F{len(rows)}"/>{extra}'
        f"<{p}sheetData>{body}</{p}sheetData></{p}worksheet>"
    )
    names = sheets or [("Payments", "visible", sheet)]
    codes = "".join(f'<numFmt numFmtId="{200 + i}" formatCode="{f}"/>' for i, f in enumerate(formats))
    parts = {
        "[Content_Types].xml": CONTENT,
        "_rels/.rels": f'<Relationships><Relationship Id="r1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>'
        + "".join(f'<sheet name="{n}" sheetId="{i}" state="{s}" r:id="s{i}"/>' for i, (n, s, _) in enumerate(names, 1))
        + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": "<Relationships>"
        + "".join(
            f'<Relationship Id="s{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(names) + 1)
        )
        + f'<Relationship Id="st" Type="{REL}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{MAIN}"><numFmts>{codes}</numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/>'
        + "".join(f'<xf numFmtId="{200 + i}"/>' for i in range(len(formats)))
        + "</cellXfs></styleSheet>",
        **{f"xl/worksheets/sheet{i}.xml": x for i, (_, _, x) in enumerate(names, 1)},
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


def t(text):
    return f'<{{p}}c r="{{ref}}" t="inlineStr"><{{p}}is><{{p}}t>{text}</{{p}}t></{{p}}is></{{p}}c>'


def n(value, style=0, formula=None):
    f = "" if formula is None else f"<{{p}}f>{formula}</{{p}}f>"
    v = "" if value is None else f"<{{p}}v>{value}</{{p}}v>"
    return f'<{{p}}c r="{{ref}}" s="{style}">{f}{v}</{{p}}c>'


XHEAD = [t(x) for x in HEAD.split(",")]


def book(*rows, **more):
    return xlsx([XHEAD, *rows], **more)


def read(data, columns=COLUMNS, header_row=1, **answers):
    return table.read(data, "list", "EUR", table.confirm(data, columns, "ana", header_row, **answers))


def only(data, **more):
    file = read(data, **more)
    assert len(file.lines) == 1
    return file.lines[0]


class Memory(dict):
    put = dict.__setitem__


# ---- Nothing is guessed ----


def test_a_new_file_is_never_read_without_a_person():
    with pytest.raises(NeedsMapping) as e:
        bankfiles.read(csv(f"Bolt,{BOLT},INV-7,730.50,EUR,"), "list.csv", "EUR")
    look = e.value.look
    assert look.suggested == {"name": 0, "supplier": 1, "reference": 2, "amount": 3, "currency": 4}
    assert {"supplier", "amount", "currency", "decimal"} <= {q.about for q in look.questions}


@pytest.mark.parametrize(
    "amount, choices", [("1.234", (",", ".")), ("1,234", (",", ".")), ("1.234,50", (",",)), ("10.5", (".",))]
)
def test_the_decimal_mark_is_asked(amount, choices):
    data = csv(f'Bolt,{BOLT},INV-7,"{amount}",EUR,')
    with pytest.raises(NeedsMapping) as e:
        table.confirm(data, COLUMNS, "ana", 1)
    assert [(q.about, q.choices) for q in e.value.look.questions] == [("decimal", choices)]


def test_two_equal_candidates_give_no_suggestion():
    assert "amount" not in table.look(csv("a,b", head="Amount,Payment amount")).suggested


def test_a_mapping_is_remembered_by_its_header_row_only():
    store = Memory()
    first = csv(f"Bolt,{BOLT},INV-7,730.50,EUR,")
    table.remember(store, table.confirm(first, COLUMNS, "ana", 1, decimal="."))
    later = b"Run of 3 March\r\n\r\n" + csv(f"Steel,{STEEL},INV-9,12.00,EUR,")
    mapping = table.recall(store, later)
    assert mapping.header_row == 3 and mapping.confirmed_by == "ana"
    assert table.read(later, "b.csv", "EUR", mapping).lines[0].reference == "INV-9"
    moved = csv("x", head="IBAN,Supplier,Invoice,Amount,Currency,Due")
    assert table.recall(store, moved) is None
    with pytest.raises(NeedsMapping):
        table.read(moved, "c.csv", "EUR", mapping)


def test_a_remembered_decimal_mark_that_no_longer_fits_is_asked_again():
    mapping = table.confirm(csv(f"Bolt,{BOLT},INV-7,730.50,EUR,"), COLUMNS, "ana", 1, decimal=".")
    with pytest.raises(NeedsMapping) as e:
        table.read(csv(f'Bolt,{BOLT},INV-8,"730,50",EUR,'), "b.csv", "EUR", mapping)
    assert [q.about for q in e.value.look.questions] == ["decimal"]


def test_a_file_without_headers_is_confirmed_every_time():
    data = b"mbrown@example.com,100.5,USD,ID001\njdoe@example.com,20.5,USD,ID002\n"
    assert table.look(data).header_row is None
    columns, store = {"supplier": 0, "amount": 1, "currency": 2, "reference": 3}, Memory()
    mapping = table.confirm(data, columns, "ana", None, decimal=".")
    table.remember(store, mapping)
    assert not store and len(table.read(data, "a.csv", "USD", mapping).lines) == 2
    with pytest.raises(NeedsMapping):
        table.read(data + b"x@example.com,1.5,USD,ID003\n", "a.csv", "USD", mapping)


# ---- One invoice, one key ----


def test_the_same_invoice_gives_the_same_key_in_every_kind_of_file():
    amount = "1250.00"
    files = [
        bankfiles.read(pain([(STEEL, "Steel Ltd", amount, "INV-2026/007")]), "a.xml", "EUR"),
        read(csv(f"STEEL LIMITED,DE89 3704 0044 0532 0130 00,inv 2026-007,{amount},EUR,"), decimal="."),
        read(
            "Betrag;Rechnung;IBAN\n1.250,00;INV-2026/007;".encode() + STEEL.encode(),
            {"amount": 0, "reference": 1, "supplier": 2},
            currency="EUR",
            decimal=",",
        ),
        read(book([t("Steel"), t(STEEL), t("INV-2026/007"), n(1250), t("EUR")])),
    ]
    keys = {
        rules.payment_key(b"s" * 32, "c1", rules.normal_account(x.supplier_id), x.reference)
        for f in files
        for x in f.lines
    }
    assert len(keys) == 1
    assert {rules.to_cents(x.amount_text) for f in files for x in f.lines} == {125000}
    assert all(x.supplier_is_iban and not x.problem for f in files for x in f.lines)


# ---- Amounts ----


@pytest.mark.parametrize(
    "text, decimal, expected",
    [
        ("1.234,50", ",", "1234.50"),
        ("1,234.50", ".", "1234.50"),
        ("1 234,50", ",", "1234.50"),
        ("1\u202f234,50", ",", "1234.50"),
        ("1'234.50", ".", "1234.50"),
        ("12,34,567.00", ".", "1234567.00"),
        ("€ 99,95", ",", "99.95"),
        ("99.95 EUR", ".", "99.95"),
        ("1.234", ",", "1234"),
        ("0.10", ".", "0.10"),
    ],
)
def test_amounts_written_as_text(text, decimal, expected):
    line = only(csv(f'Bolt,{BOLT},INV-7,"{text}",EUR,'), decimal=decimal)
    assert (line.amount_text, line.problem) == (expected, None)


@pytest.mark.parametrize(
    "text, decimal, code",
    [
        ("1.234", ".", "AM12"),
        ("-5.00", ".", "AM12"),
        ("(5.00)", ".", "AM12"),
        ("5.00-", ".", "AM12"),
        ("0.00", ".", "AM01"),
        ("12,34.50", ".", "AM12"),
        ("1.2.3", ".", "AM12"),
        ("$5.00", ".", "AM03"),
        ("USD 5.00", ".", "AM03"),
        ("abc", "", "AM12"),
        ("", "", "AM12"),
        ("=SUM(D1:D9)", "", "AM12"),
        ("5.00 5.00", ".", "AM12"),
        ("1e3", "", "AM12"),
    ],
)
def test_amounts_that_are_held(text, decimal, code):
    assert only(csv(f'Bolt,{BOLT},INV-7,"{text}",EUR,'), decimal=decimal).problem[0] == code


def test_numbers_in_a_workbook():
    rows = [
        n("0.30000000000000004"),
        n("1234.567"),
        n("1E3"),
        n("-4"),
        n("19.990000000000002", formula="1+1"),
        n(None, formula="1+1"),
        '<{p}c r="{ref}" t="e"><{p}v>#REF!</{p}v></{p}c>',
        n("45000", 1),
        n("1.5", 2),
        n("5", 3),
    ]
    file = read(
        book(
            *([t("Bolt"), t(BOLT), t(f"INV-{i}"), cell, t("EUR")] for i, cell in enumerate(rows)),
            formats=("#,##0,", "[$$-409]#,##0.00"),
        )
    )
    assert [(x.amount_text, x.problem and x.problem[0]) for x in file.lines] == [
        ("0.3", None),
        ("1234.567", "AM12"),
        ("1000", None),
        ("-4", "AM12"),
        ("19.99", None),
        ("", "AM12"),
        ("", "AM12"),
        ("", "AM12"),
        ("", "AM12"),
        ("5", "AM03"),
    ]
    assert any("formulas were read as last saved: rows 6" in note for note in file.notes)


# ---- Invoice numbers and suppliers ----


def test_invoice_numbers_that_a_spreadsheet_changed_are_held():
    cells = [n(1001), n(7, 2), n(7, 3), n("45000", 1), n("12.5"), n("1234567890123456"), n(7, 4)]
    file = read(
        book(
            *([t("Bolt"), t(BOLT), cell, n(5), t("EUR")] for cell in cells),
            formats=("0000", "&quot;INV-&quot;000", "0.00"),
        )
    )
    assert [(x.reference, bool(x.problem)) for x in file.lines] == [
        ("1001", False),
        ("0007", False),
        ("INV-007", False),
        ("2023-03-15", True),
        ("12.5", True),
        ("1234567890123460", True),
        ("7", True),
    ]


def test_invoice_numbers_in_a_csv():
    file = read(
        csv(
            f'Bolt,{BOLT},"=""0012""",5,EUR,',
            f"Bolt,{BOLT},1.2E+15,5,EUR,",
            f'Bolt,{BOLT},"INV-1, INV-2",5,EUR,',
            f"Bolt,{BOLT},Smith & Sons 12,5,EUR,",
            f"Bolt,{BOLT},,5,EUR,",
        )
    )
    assert [(x.reference, bool(x.problem), rules.looks_like(x.reference)) for x in file.lines] == [
        ("0012", False, "one"),
        ("1.2E+15", True, "many"),
        ("INV-1, INV-2", False, "many"),
        ("Smith & Sons 12", False, "unclear"),
        ("", False, "none"),
    ]


# ---- Rows that are not payments ----


def test_blank_rows_totals_and_repeated_headers():
    file = read(
        csv(
            f"Bolt,{BOLT},A1,10.00,EUR,",
            "",
            ",,,,,",
            f"Steel,{STEEL},A2,20.00,EUR,",
            "Subtotal,,,30.00,,",
            HEAD,
            f"Total Energies,{BOLT},A3,5.00,EUR,",
            "Total:,,,35.00,,",
            ",,,35.00,,",
            "Printed by Ana,,,,,",
        ),
        decimal=".",
    )
    assert [(x.row, x.name) for x in file.lines] == [(2, "Bolt"), (5, "Steel"), (8, "Total Energies")]
    assert [row for row, _ in file.skipped] == [6, 7, 9, 10, 11]
    assert len([x for x in file.notes if "is not a payment" in x]) == 5


def test_a_total_that_does_not_fit_refuses_the_file():
    with pytest.raises(BadFile, match="add up to 30.00") as e:
        read(csv(f"Bolt,{BOLT},A1,10.00,EUR,", f"Steel,{STEEL},A2,20.00,EUR,", "Total,,,99.00,,"), decimal=".")
    assert e.value.code == "AM10"


def test_an_amount_without_a_supplier_is_kept_and_held():
    file = read(csv(f"Bolt,{BOLT},A1,10,EUR,", ",,,7,EUR,"))
    assert file.lines[1].problem == ("AC01", "There is no supplier on this row.")


def test_rows_already_marked_as_paid_are_held():
    rows = [
        f"Bolt,{BOLT},A{i},5,EUR,,{s}"
        for i, s in enumerate(["Paid", "Voided", "Awaiting payment", "paid by Ana on Monday", "income"])
    ]
    file = read(csv(*rows, head=HEAD + ",Status"))
    assert [bool(x.problem) for x in file.lines] == [True, True, False, False, True]
    assert file.lines[0].problem[1].startswith('Column G says "Paid"')


def test_a_report_with_title_and_group_lines():
    data = b'My Firm\nUnpaid Bills\n"As of 1 May, 2026"\n,Num,Amount\nBolt\n,A1,640.00\nTotal for Bolt,,$640.00\n\n"Printed, 2 May"\n'
    file = read(data, {"supplier": 0, "reference": 1, "amount": 2}, header_row=4, currency="USD", decimal=".")
    assert [(x.row, x.problem[1]) for x in file.lines] == [(6, "There is no supplier on this row.")]
    assert [row for row, _ in file.skipped] == [5, 7, 9]


def test_hidden_rows_columns_and_sheets_are_named():
    row = [t("Bolt"), t(BOLT), t("A1"), n(10), t("EUR")]
    data = book(
        row,
        ('hidden="1"', [t("Bolt"), t(BOLT), t("A2"), n(10), t("EUR")]),
        extra='<cols><col min="4" max="4" hidden="1"/></cols>',
    )
    file = read(data)
    assert len(file.lines) == 2
    assert any("hidden in the sheet but are read all the same: 3" in x for x in file.notes)
    assert any("amount column (D) is hidden" in x for x in file.notes)


def test_two_sheets_ask_which_one():
    sheet = (
        f'<worksheet xmlns="{MAIN}"><sheetData><row r="1">'
        + "".join(c.format(ref=f"{table.letter(i)}1", p="") for i, c in enumerate(XHEAD))
        + "</row>"
    )
    one = (
        sheet
        + f'<row r="2"><c r="B2" t="str"><v>{BOLT}</v></c><c r="C2"><v>5</v></c><c r="D2"><v>5</v></c></row></sheetData></worksheet>'
    )
    data = xlsx(
        [],
        sheets=[("March", "visible", one), ("April", "visible", one.replace("<v>5<", "<v>6<")), ("Old", "hidden", one)],
    )
    columns = {k: v for k, v in COLUMNS.items() if k != "currency"}
    with pytest.raises(NeedsMapping) as e:
        table.confirm(data, columns, "ana", 1, currency="EUR")
    assert e.value.look.questions[0].choices == ("March", "April")
    mapping = table.confirm(data, columns, "ana", 1, currency="EUR", sheet="April")
    file = table.read(data, "a.xlsx", "EUR", mapping)
    assert file.lines[0].amount_text == "6" and "Other sheets were not read: March, Old." in file.notes
    store = Memory()
    table.remember(store, mapping)
    with pytest.raises(NeedsMapping):  # both sheets carry the remembered headers
        table.read(data, "a.xlsx", "EUR", table.recall(store, data))


# ---- Dates ----


@pytest.mark.parametrize(
    "text, order, expected",
    [
        ("2026-03-04", "", "2026-03-04"),
        ("03/04/2026", "dmy", "2026-04-03"),
        ("03/04/2026", "mdy", "2026-03-04"),
        ("4 Mar 2026", "", "2026-03-04"),
    ],
)
def test_dates(text, order, expected):
    line = only(csv(f'Bolt,{BOLT},A1,5,EUR,"{text}"'), columns={**COLUMNS, "date": 5}, date_order=order)
    assert (line.date, line.problem) == (expected, None)


def test_dates_that_need_an_answer_or_make_no_sense():
    data, columns = csv(f"Bolt,{BOLT},A1,5,EUR,25/12/2026"), {**COLUMNS, "date": 5}
    with pytest.raises(NeedsMapping) as e:
        table.confirm(data, columns, "ana", 1)
    assert e.value.look.questions[0].about == "date_order"
    assert only(data, columns=columns, date_order="mdy").problem[0] == "DT01"
    assert only(book([t("Bolt"), t(BOLT), t("A1"), n(5), t("EUR"), n(46000, 1)]), columns=columns).date == "2025-12-09"


# ---- Letters and separators ----


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_encodings_that_leave_no_doubt(encoding):
    data = (HEAD + f"\nMüller,{BOLT},Ä1,5,EUR,\n").encode(encoding)
    assert (only(data).name, only(data).reference) == ("Müller", "Ä1")


def test_an_unclear_encoding_is_asked():
    data = (HEAD + f"\nMüller,{BOLT},A1,5,EUR,\n").encode("cp1252")
    with pytest.raises(NeedsMapping) as e:
        table.confirm(data, COLUMNS, "ana", 1)
    assert "Müller" in e.value.look.questions[0].text
    assert only(data, encoding="cp1252").name == "Müller"


@pytest.mark.parametrize(
    "data, reason",
    [
        (b"", "empty"),
        (b"a\0b,c", "not a text file"),
        (b'A,B\n"x,1\n', "never closed"),
        (b"just words\n", "no columns"),
        (b"PK\x03\x04junk", "not a readable"),
        (b"\xd0\xcf\x11\xe0" + b"0" * 600, "old .xls"),
    ],
)
def test_files_that_are_not_tables(data, reason):
    with pytest.raises(BadFile, match=reason):
        table.look(data)


def test_a_zip_that_grows_too_large_and_a_doctype_are_refused(monkeypatch):
    with pytest.raises(BadFile, match="DOCTYPE"):
        table.look(
            xlsx([], sheets=[("A", "visible", '<!DOCTYPE d [<!ENTITY a "b">]><worksheet><sheetData/></worksheet>')])
        )
    monkeypatch.setattr(xlsx_grid, "MAX_UNPACKED", 1000)
    with pytest.raises(BadFile, match="too large"):
        table.look(book([t("a")]))


# ---- The file given back ----

DONE = {2: Result("Paid", "2026-12-22", "abc123"), 4: Result("Held: =1+1, see note")}


def test_a_csv_keeps_every_original_byte():
    lines = [HEAD, f'"Bolt ""SA""",{BOLT},A1,"1,234.50",EUR,', "", f"Steel,{STEEL},A2,5.00", "Total,,,1239.50,,"]
    data = "\r\n".join(lines).encode()
    back = table_writer.write(data, table.confirm(data, COLUMNS, "ana", 1, decimal="."), DONE)
    assert back.decode().split("\r\n") == [
        lines[0] + ",Status,Date,Receipt",
        lines[1] + ",Paid,2026-12-22,abc123",
        "",
        lines[3] + ',,,"Held: =1+1, see note",,',
        lines[4],
    ]


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_a_csv_keeps_its_encoding(encoding):
    data = (HEAD + f"\nMüller,{BOLT},A1,5,EUR,\n").encode(encoding)
    answers = {"encoding": "cp1252"} if encoding == "cp1252" else {}
    back = table_writer.write(data, table.confirm(data, COLUMNS, "ana", 1, **answers), {2: Result("Paid")})
    assert back.decode(encoding) == HEAD + f",Status,Date,Receipt\nMüller,{BOLT},A1,5,EUR,,Paid,,\n"


@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@SUM(A1)", " =1", "\t=1", "＝1"])
def test_nothing_we_add_can_run_as_a_formula(value):
    data = csv(f"Bolt,{BOLT},A1,5,EUR,")
    back = table_writer.write(data, table.confirm(data, COLUMNS, "ana", 1), {2: Result(value)}).decode()
    assert ",EUR,,'" in back or ",EUR,,\"'" in back


@pytest.mark.parametrize("prefix", ["", "x"])
def test_a_workbook_keeps_every_other_byte(prefix):
    p = prefix and prefix + ":"
    data = book(
        ('spans="1:6"', [t("Bolt"), t(BOLT), t("A1"), n(5, 1 - 1, "2+3"), t("EUR")]),
        [t("Steel"), t(STEEL), t("A2"), n(6), t("EUR")],
        prefix=prefix,
    )
    back = table_writer.write(data, table.confirm(data, COLUMNS, "ana", 1), {2: Result("Paid", "2026-12-22", "a<b&c")})
    old, new = (xlsx_grid.unpack(x) for x in (data, back))
    sheet = "xl/worksheets/sheet1.xml"
    assert {k: v for k, v in old.items() if k != sheet} == {k: v for k, v in new.items() if k != sheet}
    added = new[sheet].decode()
    assert (
        f'<{p}c r="G2" t="inlineStr"><{p}is><{p}t xml:space="preserve">Paid</{p}t></{p}is></{p}c>' in added
        and "a&lt;b&amp;c" in added
    )
    assert 'ref="A1:I3"' in added and "spans" not in added
    again = table.look(back)
    assert [h[2] for h in again.headers][-3:] == ["Status", "Date", "Receipt"]


def test_a_signed_workbook_is_not_changed():
    data = book([t("Bolt"), t(BOLT), t("A1"), n(5), t("EUR")])
    out = io.BytesIO(data)
    with zipfile.ZipFile(out, "a") as z:
        z.writestr("_xmlsignatures/sig1.xml", "<x/>")
    signed = out.getvalue()
    with pytest.raises(BadFile, match="signature"):
        table_writer.write(signed, table.confirm(signed, COLUMNS, "ana", 1), {2: Result("Paid")})


def test_an_existing_status_column_is_left_alone():
    data = csv("Bolt,x,A1,5,EUR,new", head="Supplier,IBAN,Invoice,Amount,Currency,Status")
    back = table_writer.write(data, table.confirm(data, COLUMNS, "ana", 1), {2: Result("Paid")}).decode()
    assert back.splitlines()[0].endswith(",Status,Payment status,Date,Receipt")


def test_sums_use_exact_decimals():
    rows = [f"Bolt,{BOLT},A{i},0.10,EUR," for i in range(3)]
    assert sum(Decimal(x.amount_text) for x in read(csv(*rows, "Total,,,0.30,,"), decimal=".").lines) == Decimal("0.30")
