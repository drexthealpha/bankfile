"""Customers pay invoices: the reference travels from the payment page to the statement, and nothing a stranger sends does harm."""

import pytest
from helpers import STEEL, pain
from lxml import etree
from stellar_sdk.sep.stellar_uri import PayStellarUri

from bankfile import rules
from bankfile.service import Problem
from bankfile.web import create_app

RF = "RF18539007547034"
PAYER = "GAAZI4TCR3TY5OJHCTJC2A4QSY6CJWJH5IAJTGKIN2ER7LBNVKOCCWN7"


def credits(service):
    """[(amount, free text, creditor reference, payer)] of the next statement."""
    number = service.make_statement("ana")
    root = etree.fromstring(service.store.one("SELECT xml FROM statements WHERE id=?", number)["xml"])
    return [
        (
            e.findtext("{*}Amt"),
            e.findtext(".//{*}Ustrd"),
            e.findtext(".//{*}CdtrRefInf/{*}Ref"),
            e.findtext(".//{*}Dbtr/{*}Nm"),
        )
        for e in root.iter("{*}Ntry")
        if e.findtext("{*}CdtDbtInd") == "CRDT"
    ]


@pytest.mark.parametrize(
    "text, found",
    [
        (RF, RF),
        ("rf18 5390 0754 7034", RF),
        ("RF18539007547043", ""),
        ("RF19539007547034", ""),
        ("INV-7", ""),
        ("", ""),
        ("RF1853900754703400000000000", ""),
        ("RF18539007547034 thanks", ""),
    ],
)
def test_only_a_reference_with_right_check_digits_counts(text, found):
    assert rules.creditor_reference(text) == found


def test_the_reference_reaches_the_statement_in_both_fields(people):
    people.service.ledger.deposit(10_000, PAYER, "rf18 5390 0754 7034")
    assert credits(people.service) == [("100.00", RF, RF, PAYER)]


@pytest.mark.parametrize(
    "memo, text",
    [
        ("", None),
        ("RF18539007547043", "RF18539007547043"),
        ("for the chairs", "for the chairs"),
        ("12", "12"),
        ("bad\x00\x1b[31m\u202e<x>&", "bad [31m <x>&"),
        ("\x07", None),
        ("\ufffd", "\ufffd"),
    ],
)
def test_anything_else_is_listed_but_never_as_a_reference(people, memo, text):
    people.service.ledger.deposit(10_000, PAYER, memo)
    assert credits(people.service) == [("100.00", text, None, PAYER)]


def test_paid_twice_is_listed_twice_and_only_once_each(people):
    for _ in range(2):
        people.service.ledger.deposit(10_000, PAYER, RF)
    people.service.receive()
    people.service.receive()
    assert credits(people.service) == [("100.00", RF, RF, PAYER)] * 2
    with pytest.raises(Problem, match="Nothing has moved"):
        people.service.make_statement("ana")


def test_parts_of_a_cent_cannot_stop_the_statement(people):
    """Anyone can send a thousandth of a cent. Before, two such halves made every later statement impossible."""
    for _ in range(3):
        people.service.ledger.deposit(0, PAYER, RF, parts=50_000)
    assert credits(people.service) == [("0.01", "Parts of a cent added up", None, None)]
    people.service.ledger.deposit(9_999, PAYER, RF, parts=99_999)
    assert credits(people.service) == [("99.99", RF, RF, PAYER), ("0.01", "Parts of a cent added up", None, None)]


def test_a_payment_between_the_two_questions_is_picked_up(people):
    ledger, balance = people.service.ledger, people.service.ledger.balance
    ledger.deposit(500, PAYER, RF)

    def late():
        ledger.balance = balance
        ledger.deposit(700, PAYER, "late")
        return balance()

    ledger.balance = late
    assert [c[0] for c in credits(people.service)] == ["5.00", "7.00"]


def test_money_in_and_out_share_one_statement(people):
    people.pay_file(pain([(STEEL, "Steel", "250.00", "INV-7")]))
    people.service.ledger.deposit(10_000, PAYER, RF)
    assert credits(people.service) == [("100.00", RF, RF, PAYER)]
    row = people.service.store.one("SELECT * FROM statements")
    assert (row["opening"], row["closing"]) == (1_000_000, 985_000)


def test_the_payment_page_needs_no_sign_in_and_catches_typing_mistakes(people):
    client = create_app(people.service).test_client()
    page = client.get("/pay", query_string={"reference": "rf18 5390 0754 7034", "amount": "1250"})
    link = etree.HTML(page.data).xpath("//a[starts-with(@href,'web+stellar:pay')]/@href")[0]
    request = PayStellarUri.from_uri(link)
    ledger = people.service.ledger
    assert (request.destination, request.amount, request.memo) == (ledger.receiver(), "1250.00", RF)
    assert f"{request.asset_code}:{request.asset_issuer}" == ledger.asset
    assert "viewBox" in page.text  # without it the page shows only a corner of the code
    for reference, amount, words in (
        (RF[:-1] + "5", "1", "typing mistake"),
        (RF, "1.005", "at most two"),
        (RF, "0", "plain number"),
        ("X" * 29, "1", "too long"),
        ("", "5", "printed on the invoice"),
        ("<script>", "x", "plain number"),
    ):
        page = client.get("/pay", query_string={"reference": reference, "amount": amount})
        assert (
            page.status_code == 200
            and words in page.text
            and "web+stellar" not in page.text
            and "<script>" not in page.text
        )
    assert "no check digits" in client.get("/pay?reference=INV-7&amount=5").text
    assert client.get("/statements").status_code == 302


def test_an_older_database_gets_the_new_columns(tmp_path):
    import sqlite3

    from bankfile.store import Store

    old = sqlite3.connect(tmp_path / "db")
    old.execute(
        "CREATE TABLE movements(id INTEGER PRIMARY KEY, kind TEXT, cents INTEGER, line_id INTEGER, tx TEXT, event TEXT, at TEXT, statement_id INTEGER)"
    )
    old.execute("INSERT INTO movements VALUES(1,'deposit',5,NULL,'t','e','2026-01-01',NULL)")
    old.commit()
    old.close()
    for _ in range(2):
        assert tuple(Store(tmp_path / "db").one("SELECT payer, memo FROM movements")) == ("", "")
