"""An order that names the supplier's bank account: the private link goes out before the first bill."""

import pytest
from helpers import OTHER, pain
from stellar_sdk import Keypair

from bankfile.service import Problem


def bill(service, account=OTHER, name="Steel Ltd", number="INV-9"):
    return service.files.upload("ana", f"{number}.xml", pain([(account, name, "900.00", number)], msg=number))


def test_the_first_bill_needs_no_second_step(service, people):
    order = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "office@steel.example")
    assert service.orders.expect_account(order, f" {OTHER.lower()} ") == OTHER
    supplier = Keypair.random()
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), supplier)
    file_id = bill(service)
    assert people.states(file_id)[0][0] == "ready"
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    assert service.ledger.holds(supplier.public_key) == 90_000


def test_a_false_bill_from_another_account_still_waits(service, people):
    order = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "office@steel.example")
    service.orders.expect_account(order, OTHER)
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), Keypair.random())
    file_id = bill(service, "BE85735556927306")
    assert people.states(file_id)[0] == ("held", "supplier")


def test_an_account_that_a_bill_named_first_gets_no_link(service, people):
    """The thief's bill came, and a colleague copies its account into a new order."""
    bill(service)
    order = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "thief@stee1.example")
    assert service.orders.expect_account(order, OTHER) == ""
    with pytest.raises(Problem, match="after the bill came"):
        people.sends_link(OTHER, "dora", order)


def test_nothing_to_do_without_an_account_or_with_a_known_one(service, people):
    order = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "office@steel.example")
    assert service.orders.expect_account(order, "") == ""
    service.orders.expect_account(order, OTHER)
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), Keypair.random())
    again = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "office@steel.example")
    assert service.orders.expect_account(again, OTHER) == ""
    assert service.orders.expect_account(again, "BE85735556927306") == ""  # one more account of a supplier we pay


def test_a_supplier_list_has_no_amounts(service, people):
    """The list of the accounting system says who, where and which account, and not how much."""
    order = service.orders.note(people.user("dora"), "Steel Ltd", "", "office@steel.example")
    assert service.orders.expect_account(order, OTHER) == OTHER
    supplier = Keypair.random()
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), supplier)
    people.signs("ben", "approve", service.batches.make("ana", bill(service)))
    assert service.ledger.holds(supplier.public_key) == 90_000
    for amount in ("0", "12,50", "much"):
        with pytest.raises(Problem, match="how much at most"):
            service.orders.note(people.user("dora"), "Steel Ltd", amount, "office@steel.example")


# ---- a new supplier whose first bill came before any order ----


def at_bank(service, people, file_id, who="carla"):
    service.releasing.paid_at_bank(who, people.lines(file_id)[0]["id"])


def test_a_new_supplier_is_paid_here_from_the_second_bill_on(service, people):
    first = bill(service)
    at_bank(service, people, first)
    assert people.lines(first)[0]["state"] == "refused"
    order = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "office@steel.example")
    second = bill(service, number="INV-10")
    supplier = Keypair.random()
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), supplier)
    people.signs("ben", "approve", service.batches.make("ana", second))
    assert service.ledger.holds(supplier.public_key) == 90_000
    again = service.files.upload("ana", "again.xml", pain([(OTHER, "Steel Ltd", "900.00", "INV-9")], msg="AGAIN"))
    held = people.lines(again)[0]
    assert (held["state"], held["hold"]) == ("held", "busy") and "was paid at your bank" in held["reason"]


def test_a_thief_who_sends_two_bills_still_gets_nothing(service, people):
    """Nobody paid his first bill at the bank, so an order that is written down after it stays too late."""
    bill(service)
    order = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "thief@stee1.example")
    second = bill(service, number="INV-10")
    with pytest.raises(Problem, match="after the bill came"):
        people.sends_link(OTHER, "dora", order)
    # Paid at the bank is said of the first bill, but the order came after the second one.
    late = service.orders.note(people.user("dora"), "Steel Ltd", "5000.00", "thief@stee1.example")
    at_bank(service, people, second - 1)
    with pytest.raises(Problem, match="after the bill came"):
        people.sends_link(OTHER, "dora", late)
    assert people.states(second)[0] == ("held", "supplier")


# ---- the company's own money ----


def test_the_company_takes_its_money_out_as_its_own_supplier(service, people):
    order = service.orders.note(people.user("dora"), "Our own company", "", "treasury@us.example")
    assert service.orders.expect_account(order, OTHER) == OTHER
    own = Keypair.random()
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), own)
    file_id = service.files.upload("ana", "out.xml", pain([(OTHER, "Our own company", "10000.00", "OUT-1")], msg="OUT"))
    batch = service.batches.make("ana", file_id)
    people.signs("ben", "approve", batch)
    assert service.ledger.holds(own.public_key) == 0
    people.signs("carla", "approve", batch)
    assert (service.ledger.holds(own.public_key), service.ledger.balance()) == (1_000_000, 0)
