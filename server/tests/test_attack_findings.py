"""Ways to pay twice that the attack tests found, and lines that were held without need."""

import time

import pytest
from conftest import COMPANY
from helpers import BOLT, OTHER, STEEL, pain

from bankfile import rules
from bankfile.core import DAY
from bankfile.service import Problem, Service
from bankfile.store import Store


def pay(people, *rows, msg):
    file_id = people.pay_file(pain(list(rows), msg=msg))
    assert {state for state, _ in people.states(file_id)} == {"paid"}, [
        line["reason"] for line in people.lines(file_id)
    ]
    return file_id


def upload(people, *rows, msg):
    return people.service.files.upload("ana", "x.xml", pain(list(rows), msg=msg))


# ---- the same supplier and amount twice in one file ----


def test_two_equal_lines_in_one_file_with_other_references(service, people):
    file_id = upload(
        people,
        (BOLT, "Bolt", "7.50", "A-1"),
        (BOLT, "Bolt", "7.50", "B-1"),
        (STEEL, "Steel", "7.50", "B-1"),
        (BOLT, "Bolt", "7.51", "B-2"),
        msg="M1",
    )
    assert people.states(file_id) == [("ready", None), ("held", "doubt"), ("ready", None), ("ready", None)]
    second = people.lines(file_id)[1]
    assert "Possible repeat of A-1" in second["reason"]
    service.releasing.clear_doubt(people.user("ben"), second["id"], "two deliveries")
    assert people.states(file_id)[1] == ("ready", None)


def test_equal_lines_that_are_expected_or_parts_of_one_line_are_not_held(service, people):
    first = upload(people, (BOLT, "Bolt", "10.00", "A-1 A-2"), msg="M1")
    service.releasing.set_references("ana", people.lines(first)[0]["id"], [("A-1", "5"), ("A-2", "5")])
    assert people.states(first) == [("ready", None)] * 2
    rent = upload(
        people,
        (STEEL, "Steel", "9.00", "R-1"),
        (STEEL, "Steel", "9.00", "R-2"),
        (STEEL, "Steel", "9.00", "R-3"),
        msg="M2",
    )
    service.releasing.clear_doubt(people.user("ben"), people.lines(rent)[1]["id"], "rent")
    service.releasing.clear_doubt(people.user("ben"), people.lines(rent)[2]["id"], "rent")
    assert people.states(rent) == [("ready", None)] * 3


# ---- our records were lost ----


def test_after_lost_records_every_line_to_an_earlier_supplier_waits_for_a_look(service, people, tmp_path):
    pay(people, (BOLT, "Bolt", "7.50", "A-1"), msg="M1")
    fresh = people.service = Service(Store(tmp_path / "new.db"), service.ledger, COMPANY, wait_seconds=2)
    for name in ("ben", "carla"):
        fresh.store.run(
            "INSERT INTO users(name, role, password, address, page) VALUES(?,'approver','x:x',?,?)",
            *(name, people.keys[name].public_key, people.pages[name].public_key),
        )
    file_id = upload(
        people, (BOLT, "Bolt", "7.50", "B-1"), (BOLT, "Bolt", "3.00", "B-2"), (BOLT, "Bolt", "7.50", "A-1"), msg="M2"
    )
    assert people.states(file_id) == [("held", "doubt"), ("held", "doubt"), ("paid", None)]
    reason = people.lines(file_id)[1]["reason"]
    assert "Older records were lost" in reason and "check this was not paid" in reason
    fresh.releasing.clear_doubt(people.user("ben"), people.lines(file_id)[1]["id"], "new invoice, looked it up")
    assert people.states(file_id)[1] == ("ready", None)

    # A supplier who joins afterwards is not concerned, and after 90 days nobody is.
    fresh.suppliers.of_account(OTHER, "New BV")
    people.enrol(OTHER)
    assert people.states(upload(people, (OTHER, "New BV", "8.00", "N-1"), msg="M3")) == [("ready", None)]
    fresh.store.put("records_lost_at", int(time.time()) - 91 * DAY)
    assert people.states(upload(people, (BOLT, "Bolt", "4.00", "B-3"), msg="M4")) == [("ready", None)]


def test_a_normal_start_does_not_think_that_records_were_lost(service, people, tmp_path):
    again = Service(service.store, service.ledger, COMPANY)
    assert again.store.get("records_lost_at") is None


# ---- a list that may be a range ----


def test_what_lies_between_the_ends_of_a_range():
    assert rules.inside_range("INV-1 - INV-3", "INV-2") and rules.inside_range("RE-2026-08 - RE-2026-12", "re 2026/10")
    for text, number in (
        ("INV-1 - INV-3", "INV-1"),
        ("INV-1 - INV-3", "INV-4"),
        ("INV-1 - INV-3", "X-2"),
        ("INV-1, INV-3", "INV-2"),
        ("SI2612-0002 - BOLT88", "SI2612-0003"),
        ("INV-1 - INV-2 - INV-4", "INV-3"),
        ("INV-3 - INV-1", "INV-2"),
        ("INV-2", "INV-2"),
    ):
        assert not rules.inside_range(text, number), (text, number)


def test_an_invoice_inside_a_paid_range_is_held(service, people):
    pay(people, (BOLT, "Bolt", "30.00", "INV-1 - INV-3"), msg="M1")
    file_id = upload(
        people,
        (BOLT, "Bolt", "11.00", "INV-2"),
        (STEEL, "Steel", "11.00", "INV-2"),
        (BOLT, "Bolt", "12.00", "INV-4"),
        msg="M2",
    )
    assert people.states(file_id) == [("held", "doubt"), ("ready", None), ("ready", None)]
    assert "may be part of INV-1 - INV-3" in people.lines(file_id)[0]["reason"]


def test_a_range_around_a_paid_invoice_is_held(service, people):
    pay(people, (BOLT, "Bolt", "11.00", "INV-2"), msg="M1")
    file_id = upload(people, (BOLT, "Bolt", "30.00", "INV-1 - INV-3"), msg="M2")
    assert people.states(file_id) == [("held", "doubt")] and "INV-2" in people.lines(file_id)[0]["reason"]


# ---- one number with ordinary words before it ----

ONE = {
    "Rechnung 1122": "1122",
    "Rechnung Nr. 408": "408",
    "Rechnungsnummer - 0801898": "0801898",
    "Invoice INV-7": "INV-7",
    "inv. no. A/7": "A/7",
    "Payment for Invoice-98765": "Invoice-98765",
    "Ref Number Merchant-123456": "Merchant-123456",
    "Facture n\u00b0 12-B": "12-B",
    "Factura n\u00famero: F1": "F1",
    "INVOICE #55": "#55",
}
HELD = (
    "Invoice 22.12.2026",
    "Invoice 2026-12-22",
    "Rechnung 2026",
    "Tel 0301234567",
    "Invoice +49301234567",
    "Invoice 030/1234567",
    "INV-7 rest",
    "Invoice INV-7 (copy)",
    "Rechnung Juli 7",
    "Invoices 7",
    "part 2",
    "second reminder 7",
    "Lohn 111",
    "22.12.2026",
    "Invoice",
)


def test_one_number_after_ordinary_words():
    assert {t: rules.the_number(t) for t in ONE} == ONE and {rules.looks_like(t) for t in ONE} == {"one"}
    assert {t: rules.looks_like(t) for t in HELD} == dict.fromkeys(HELD, "unclear")


@pytest.mark.parametrize(
    "first, second",
    [
        ("Invoice 1122", "1122"),
        ("1122", "Rechnung Nr. 1122"),
        ("INV-7", "Payment for inv 7"),
        ("Payment for inv 7", "INV-7"),
        ("Invoice-98765", "98765"),
        ("98765", "Invoice-98765"),
    ],
)
def test_words_before_a_number_do_not_open_a_second_payment(service, people, first, second):
    pay(people, (BOLT, "Bolt", "11.00", first), msg="M1")
    file_id = upload(people, (BOLT, "Bolt", "12.00", second), msg="M2")
    assert people.states(file_id)[0][0] == "held"
    with pytest.raises(Problem, match="No line"):
        service.batches.make("ana", file_id)
