"""Reading payment files: both versions, hostile XML, wrong totals."""

from pathlib import Path

import pytest
from helpers import BOLT, STEEL, pain

import bankfiles
from bankfile import rules
from bankfiles import xmlsafe

SAMPLES = Path(__file__).parent / "samples"
ROWS = [(STEEL, "Steel Ltd", "1250.00", "INV-7"), (BOLT, "Bolt SA", "730.5", "BOLT/88")]


def read(data, name="a.xml"):
    return bankfiles.read(data, name, "EUR")


@pytest.mark.parametrize("version", [f"{n:02d}" for n in range(3, 12) if n != 5])  # 05 has no schema here
def test_every_accepted_version_gives_the_same_lines(version):
    """The file is built for the version, fits its official schema, and is read the same way."""
    data = pain(ROWS, version=version)
    assert xmlsafe.schema_errors(xmlsafe.read(data), f"pain.001.001.{version}") == []
    file = read(data)
    assert [(x.row, x.supplier_id, x.name, x.amount_text, x.reference, x.date) for x in file.lines] == [
        (1, STEEL, "Steel Ltd", "1250.00", "INV-7", "2026-01-02"),
        (2, BOLT, "Bolt SA", "730.5", "BOLT/88", "2026-01-02"),
    ]
    assert file.version.endswith(version) and file.notes == []


def test_real_files_from_two_accounting_systems():
    bare, joined = (
        read((SAMPLES / f).read_bytes()) for f in ("no-invoice-numbers.xml", "own-number-and-supplier-number.xml")
    )
    assert [x.reference for x in bare.lines] == ["", "", ""]
    assert [x.reference for x in joined.lines] == [
        "SI2612-0002 - BOLT88",
        "SI2612-0003 - UNK-3",
        "SI2612-0001 - RE-2026-0417",
    ]
    assert joined.notes and "official format" in joined.notes[0]


@pytest.mark.parametrize(
    "head, reference",
    [
        ('<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>', "&x;"),
        ('<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>', "&b;"),
        ('<!DOCTYPE d SYSTEM "http://127.0.0.1:1/x.dtd">', "INV"),
    ],
)
def test_entities_and_outside_files_are_refused(head, reference):
    data = pain([(STEEL, "S", "1.00", "REF")], head=head).replace(b"REF", reference.encode())
    with pytest.raises(bankfiles.BadFile, match="DOCTYPE"):
        read(data)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"<a",
        b"<a/>",
        b"x" * (xmlsafe.MAX_BYTES + 1),
        b"<Document xmlns='urn:iso:std:iso:20022:tech:xsd:pain.001.001.13'/>",
        b"<Document xmlns='urn:iso:std:iso:20022:tech:xsd:pain.001.001.02'/>",
        b"<a>" * 100_000,
    ],
)
def test_unreadable_files_are_refused(data):
    with pytest.raises(bankfiles.BadFile):
        read(data)


@pytest.mark.parametrize(
    "change, code",
    [({"count": 3}, "AM18"), ({"total": "1.00"}, "AM10"), ({"total": "NaN"}, "AM10"), ({"count": ""}, "AM18")],
)
def test_wrong_totals_refuse_the_whole_file(change, code):
    with pytest.raises(bankfiles.BadFile) as error:
        read(pain(ROWS, **change))
    assert error.value.code == code and error.value.msg_id == "M1"


def test_a_comment_cannot_cut_an_amount():
    assert read(pain(ROWS).replace(b">1250.00<", b">12<!-- -->50.00<")).lines[0].amount_text == "1250.00"


def test_versions_without_a_schema_here_are_read_and_say_that_no_check_was_made():
    space = b"urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"
    for name in (
        b"urn:iso:std:iso:20022:tech:xsd:pain.001.002.03",
        b"urn:iso:std:iso:20022:tech:xsd:pain.001.003.03",
        b"http://www.six-interbank-clearing.com/de/pain.001.001.03.ch.02.xsd",
        b"urn:iso:std:iso:20022:tech:xsd:pain.001.001.05",
    ):
        file = read(pain(ROWS).replace(space, name))
        assert len(file.lines) == 2 and "no official schema" in file.notes[0]


def test_an_amount_worth_another_currency_counts_in_the_total_but_is_not_paid():
    worth = b'<EqvtAmt><Amt Ccy="EUR">1250.00</Amt><CcyOfTrf>USD</CcyOfTrf></EqvtAmt>'
    file = read(pain(ROWS).replace(b'<InstdAmt Ccy="EUR">1250.00</InstdAmt>', worth))
    assert file.lines[0].problem[0] == "AM12" and file.lines[1].problem is None


def test_transfer_with_advice_is_a_transfer():
    assert read(pain(ROWS).replace(b"TRF", b"TRA")).lines[0].problem is None
    assert "not a transfer" in read(pain(ROWS).replace(b"TRF", b"CHK")).lines[0].problem[1]


def test_what_counts_as_exactly_one_reference():
    shapes = {
        "INV-7": "one",
        "BOLT/88": "one",
        "2026/117": "one",
        "Invoice INV-7": "one",
        "Office rent December": "unclear",
        "Testing": "unclear",
        "INV-1, INV-2": "many",
        "INV-1/INV-2": "many",
        "RECHNUNG 1111 1112": "many",
        "-": "none",
    }
    assert {t: rules.looks_like(t) for t in shapes} == shapes
    assert {"BOLT88", "88", "SI26120002"} <= rules.references_in("SI2612-0002 - BOLT/88")


def test_what_counts_as_a_clean_list():
    clean = {
        "G-1 - G-2": 2,
        "INV-1, INV-2, INV-3": 3,
        "A1+A2": 2,
        "SI2612-0002 - BOLT88": 2,
        "1111; 1112; 1113": 3,
        "99, 100": 2,
        "BOLT/88 / BOLT/89": 2,
    }
    assert {t: len(rules.clean_list(t)) for t in clean} == clean
    for text in (
        "G-1",
        "G-1 G-2",
        "G-1 - G-2, G-3",
        "Invoices G-1, G-2",
        "G-1, G-2 thanks",
        "INV-1, 2",
        "1111 - 1113",
        "1111, 12",
        "G-1, G/1",
        "G-1, 12.12.2026",
        "INV-1, DEPOSIT",
        "INV-1,",
        "",
        ", ".join(f"A{n}" for n in range(21)),
    ):
        assert rules.clean_list(text) == [], text


def test_two_structured_invoices_on_one_line_are_marked():
    two = b"<RmtInf><Strd><RfrdDocInf><Nb>A1</Nb></RfrdDocInf><RfrdDocInf><Nb>A2</Nb></RfrdDocInf></Strd></RmtInf>"
    line = read(pain(ROWS[:1]).replace(b"<RmtInf><Ustrd>INV-7</Ustrd></RmtInf>", two)).lines[0]
    assert line.many_invoices and line.reference == "A1 + A2"


def test_references_amounts_and_accounts():
    assert rules.normal_reference(" inv-7 / 2026 ") == "INV72026"
    assert rules.normal_reference("--") == rules.normal_reference("Not provided") == ""
    assert [rules.to_cents(t) for t in ("7", "7.5", "7.50", "7.500", "6.996", "-1", "1e3", "1,00", "", "٣")] == [
        700,
        750,
        750,
        750,
        None,
        None,
        None,
        None,
        None,
        None,
    ]
    assert rules.iban_ok(STEEL) and not rules.iban_ok("DE00NOTANIBAN") and not rules.iban_ok(STEEL[:-1] + "1")


def test_key_ignores_spelling_but_not_supplier():
    key = rules.payment_key(b"s", "c", "A", "inv-7")
    assert key == rules.payment_key(b"s", "c", "A", "INV 7")
    assert key not in (
        rules.payment_key(b"s", "c", "B", "INV7"),
        rules.payment_key(b"t", "c", "A", "INV7"),
        rules.payment_key(b"s", "cA", "", "INV7"),
    )
