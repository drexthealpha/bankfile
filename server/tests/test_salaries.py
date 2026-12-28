"""Salaries: the text of the line is its reference, and the statement books them as one sum without names."""

import pytest
from helpers import BOLT, OTHER, STEEL, pain
from lxml import etree

from bankfiles import read, xmlsafe

ANNA, BORIS = BOLT, STEEL
SEPTEMBER = "Gehalt September 2026"


def salaries(rows, msg, date="2026-09-28", mark=b"<CtgyPurp><Cd>SALA</Cd></CtgyPurp>"):
    """The mark stands once for the whole payment block, as accounting systems write it."""
    data = pain(rows, msg=msg, date=date)
    return (
        data.replace(b"<PmtMtd>TRF</PmtMtd>", b"<PmtMtd>TRF</PmtMtd><PmtTpInf>" + mark + b"</PmtTpInf>")
        if mark
        else data
    )


def upload(people, *rows, msg, **options):
    return people.service.files.upload("ana", "s.xml", salaries(list(rows), msg, **options))


def pay(people, file_id):
    people.signs("ben", "approve", people.service.batches.make("ana", file_id))


def entries(people):
    root = etree.fromstring(
        people.service.store.one("SELECT xml FROM statements WHERE id=?", people.service.books.make_statement("ana"))[
            "xml"
        ]
    )
    assert xmlsafe.schema_errors(root, "camt.053.001.02") == []
    return root, list(root.iter("{*}Ntry"))


def test_the_reader_finds_the_mark_on_the_block_the_line_and_the_purpose():
    line = pain([(ANNA, "Anna", "1", "Lohn 9")])
    per_line = line.replace(b"</PmtId>", b"</PmtId><PmtTpInf><CtgyPurp><Cd>SALA</Cd></CtgyPurp></PmtTpInf>")
    purpose = line.replace(b"<RmtInf>", b"<Purp><Cd>SALA</Cd></Purp><RmtInf>")
    supplier = line.replace(b"<RmtInf>", b"<Purp><Cd>SUPP</Cd></Purp><RmtInf>")
    found = [
        read(data, "a.xml", "EUR").lines[0]
        for data in (salaries([(ANNA, "Anna", "1", "Lohn 9")], "M"), per_line, purpose, line, supplier)
    ]
    assert [x.salary for x in found] == [True, True, True, False, False]


def test_a_salary_needs_no_typing_and_is_paid_once_for_each_text(people):
    first = upload(people, (ANNA, "Anna", "325.00", SEPTEMBER), (BORIS, "Boris", "298.05", SEPTEMBER), msg="S1")
    assert people.states(first) == [("ready", None)] * 2
    pay(people, first)
    again = upload(
        people, (ANNA, "Anna", "325.00", "GEHALT  September-2026"), (ANNA, "Anna", "20.00", SEPTEMBER), msg="S2"
    )
    assert people.states(again) == [("held", "repeat")] * 2  # the same text, whatever the amount
    october = upload(
        people,
        (ANNA, "Anna", "325.00", "Gehalt Oktober 2026"),
        (BORIS, "Boris", "298.05", "Gehalt Oktober 2026"),
        msg="S3",
        date="2026-10-28",
    )
    assert people.states(october) == [("ready", None)] * 2  # the next month's equal salary is no repeat


def test_two_texts_for_the_same_month_are_held_as_a_possible_repeat(people):
    pay(people, upload(people, (ANNA, "Anna", "325.00", SEPTEMBER), msg="S1"))
    again = upload(
        people,
        (ANNA, "Anna", "325.00", "Salary September 2026"),
        (ANNA, "Anna", "50.00", "Bonus September 2026"),
        msg="S2",
        date="2026-09-30",
    )
    assert people.states(again) == [("held", "doubt"), ("ready", None)]
    assert "Possible repeat" in people.lines(again)[0]["reason"]
    days_later = upload(people, (ANNA, "Anna", "325.00", "Salary Sept"), msg="S3", date="2026-10-02")
    assert people.states(days_later) == [("held", "doubt")]  # another month in the calendar, but only days later


def test_a_salary_and_an_invoice_of_the_same_amount_are_still_compared(people):
    pay(people, upload(people, (ANNA, "Anna", "325.00", SEPTEMBER), msg="S1"))
    invoice = upload(people, (ANNA, "Anna", "325.00", "R-1"), msg="S2", date="2026-11-28", mark=b"")
    assert people.states(invoice) == [("held", "doubt")]


def test_a_text_without_the_mark_is_judged_as_before_and_an_empty_salary_text_is_held(people):
    assert people.states(upload(people, (ANNA, "Anna", "325.00", SEPTEMBER), msg="S1", mark=b"")) == [
        ("held", "unclear")
    ]
    empty = upload(people, (ANNA, "Anna", "325.00", ""), msg="S2")
    assert people.states(empty) == [("held", "reference")]
    people.service.releasing.set_references("ana", people.lines(empty)[0]["id"], [(SEPTEMBER, "")])
    assert people.states(empty) == [("ready", None)]


def test_the_statement_books_salaries_as_one_sum_without_names(people):
    file_id = upload(
        people, (ANNA, "Anna Example", "325.00", SEPTEMBER), (BORIS, "Boris Example", "298.05", SEPTEMBER), msg="PAY-9"
    )
    pay(people, file_id)
    people.pay_file(pain([(ANNA, "Bolt SA", "10.00", "B-1")], msg="INV"))
    root, found = entries(people)
    text = etree.tostring(root).decode()
    assert (
        not any(secret in text for secret in ("Anna", "Boris", BORIS, SEPTEMBER, "325.00", "298.05"))
        and "Bolt SA" in text
    )
    assert [e.findtext("{*}Amt") for e in found] == ["623.05", "10.00"]
    batch = found[0].find("{*}NtryDtls/{*}Btch")
    assert [batch.findtext("{*}" + tag) for tag in ("MsgId", "NbOfTxs", "TtlAmt", "CdtDbtInd")] == [
        "PAY-9",
        "2",
        "623.05",
        "DBIT",
    ]
    assert "Salaries, 2 payments" in found[0].findtext("{*}AddtlNtryInf")


def test_salaries_of_two_batches_are_two_bookings_and_the_approver_sees_every_line(people):
    ids = [
        upload(people, (who, name, "300.00", SEPTEMBER), msg=msg)
        for who, name, msg in ((ANNA, "Anna", "S1"), (BORIS, "Boris", "S2"))
    ]
    for file_id in ids:
        batch = people.service.batches.make("ana", file_id)
        shown = people.service.signing.begin(people.user("ben"), "approve", str(batch))["check"]["lines"]
        assert len(shown) == 1 and shown[0]["name"] in ("Bolt SA", "Steel Ltd") and shown[0]["invoices"] == [SEPTEMBER]
        people.signs("ben", "approve", batch)
    assert [e.findtext("{*}Amt") for e in entries(people)[1]] == ["300.00", "300.00"]


@pytest.mark.parametrize("text", ["Lön september 2026 anst 710996", "INV-1, INV-2", "Lohn 28.09.2026", "Gehalt"])
def test_any_text_counts_as_a_whole(people, text):
    people.service.suppliers.of_account(OTHER, "New")
    people.enrol(OTHER)
    file_id = upload(people, (OTHER, "New", "5.00", text), msg="S1")
    assert people.states(file_id) == [("ready", None)] and len(people.lines(file_id)) == 1
    pay(people, file_id)
    assert people.states(upload(people, (OTHER, "New", "6.00", text), msg="S2")) == [("held", "repeat")]
