"""Bills of thieves, and honest suppliers whom nobody paid before. Each attack ends with the thief's wallet empty."""

import time

import pytest
from helpers import OTHER, STEEL, coded, pain, sign
from stellar_sdk import Keypair

from bankfile.orders import same_contact
from bankfile.service import Problem

REAL, FALSE = (
    "office@steel.example",
    "office@stee1-billing.example",
)  # the contact of the order, and the one on the bill


def bill(service, name="Steel Ltd", amount="900.00", number="INV-9", who="ana"):
    """A file with a bill that asks for money to an account that nobody here has paid. `who` may have changed it by hand."""
    return service.upload(who, f"{number}.xml", pain([(OTHER, name, amount, number)], msg=number))


def try_to_pay(service, people, file_id):
    """Whatever anybody can do about the file without the check: release, batch, approve. Returns the line's state."""
    line = people.lines(file_id)[0]
    if line["hold"] == "doubt":
        service.clear_doubt(people.user("ben"), line["id"], "I called the number on the bill, he says it is right")
    with pytest.raises(Problem, match="No line"):
        service.make_batch("ana", file_id)
    return people.states(file_id)[0]


def answers(people, contact, token, thief, supplier):
    """The link reaches whoever reads this contact, and that person says where to pay."""
    people.supplier_says(OTHER, token, thief if contact == FALSE else supplier)


def test_nobody_asks_and_the_approver_believes_the_number_on_the_bill(service, people):
    file_id = bill(service)
    assert try_to_pay(service, people, file_id) == ("held", "supplier")
    # The approver has no button for it, and what he could send by hand is refused.
    for name in ("ben", "carla"):
        with pytest.raises(Problem, match="who ordered"):
            people.signs(name, "vouch", f"{people.order('dora')}|{OTHER}|{'ab' * 32}")
    thief, code = Keypair.random(), Keypair.random()
    payee = bytes.fromhex(service._supplier(OTHER)["payee_hash"])
    with pytest.raises(Exception, match="ordered from this supplier"):
        said = coded(service, code, OTHER, thief.public_key)
        service.ledger.draft("link", [thief.public_key], payee=payee, address=thief.public_key, code=said)
    assert service.ledger.balance() == 1_000_000


@pytest.mark.parametrize("name", ["Steel Ltd", "Steel Limited", "Stee1 Ltd", "STEEL LTD.", "Steel Holding"])
def test_a_changed_account_under_the_same_or_a_changed_name(service, people, name):
    """ "Our account has changed." The link goes to the contact of the order, so the real supplier gets it."""
    order, file_id = people.order("dora", contact=REAL), bill(service, name)
    assert try_to_pay(service, people, file_id) == ("held", "supplier")
    supplier, thief = Keypair.random(), Keypair.random()
    answers(people, REAL, people.sends_link(OTHER, "dora", order), thief, supplier)
    people.signs("ben", "approve", service.make_batch("ana", file_id))
    assert service.ledger.holds(supplier.public_key) == 90_000 and not service.ledger.holds(thief.public_key)


def test_a_colleague_who_gives_the_contact_of_the_thief(service, people):
    """The lazy lookup: the colleague wrote nothing down, and copies the contact out of the bill or his mail."""
    file_id = bill(service)
    order = people.order("dora", contact=FALSE, first=False)
    with pytest.raises(Problem, match="Another colleague must first"):
        people.sends_link(OTHER, "dora", order)
    with pytest.raises(Problem, match="Another colleague must do"):
        service.second_contact(people.user("dora"), order, FALSE)
    with pytest.raises(Problem, match="gave another contact.*may be false"):
        service.second_contact(people.user("ana"), order, REAL)
    with pytest.raises(Problem, match="gave a contact already"):  # one try, so nobody can guess until it fits
        service.second_contact(people.user("ana"), order, FALSE)
    with pytest.raises(Problem, match="Another colleague must first"):
        people.sends_link(OTHER, "dora", order)
    assert try_to_pay(service, people, file_id) == ("held", "supplier")


def test_a_second_bill_from_another_account_does_not_make_the_order_older(service, people):
    """The colleague copies the contact from the first false bill. The thief hears nothing and sends a second one."""
    service.upload("ana", "first.xml", pain([("BE85735556927306", "Stee1 Limited", "900.00", "INV-8")], msg="INV-8"))
    order = people.order("dora", contact=FALSE, first=False)
    file_id = bill(service)
    with pytest.raises(Problem, match="Another colleague must first"):
        people.sends_link(OTHER, "dora", order)
    assert try_to_pay(service, people, file_id) == ("held", "supplier")


def test_a_supplier_who_lost_the_old_account(service, people):
    """ "We lost our old wallet, pay us here": nobody can say so but who gets a new link at the contact of the order."""
    steel, thief, payee = Keypair.random(), Keypair.random(), bytes.fromhex(service._supplier(STEEL)["payee_hash"])
    token = people.sends_link(STEEL, "dora", people.order("dora", contact=REAL))
    wrong = coded(service, thief, STEEL, thief.public_key)
    request = service.supplier_next(token, thief.public_key, wrong, True)  # a wallet must first take the token
    service.supplier_signed(token, request["id"], thief.public_key, sign(thief, request))
    with pytest.raises(Problem, match="link that the company sent"):
        service.supplier_next(token, thief.public_key, wrong, True)
    people.supplier_says(STEEL, token, steel, lost=True)
    time.sleep(1.1)
    service.recover()
    assert service.ledger.payee(payee) == steel.public_key
    people.pay_file(pain([(STEEL, "Steel Ltd", "30.00", "INV-30")]))
    assert service.ledger.holds(steel.public_key) == 3_000


def test_an_honest_new_supplier_with_a_public_contact(service, people):
    """Nobody had written the order down, so a second colleague gives the contact too. It is the same company's."""
    file_id = bill(service, "New BV")
    order = people.order("dora", "New BV", contact="anna@new.example", first=False)
    service.second_contact(people.user("carla"), order, "Info@new.example")
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), Keypair.random())
    people.signs("ben", "approve", service.make_batch("ana", file_id))
    assert people.states(file_id) == [("paid", None)]


def test_an_honest_new_supplier_without_a_public_contact(service, people):
    """A craftsman with only a mobile telephone. Dora wrote the order down when she ordered, so she asks nobody."""
    order, file_id = people.order("dora", "J. Smit", contact="06 1234 5678"), bill(service, "J. Smit")
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), Keypair.random())
    people.signs("ben", "approve", service.make_batch("ana", file_id))
    assert people.states(file_id) == [("paid", None)]


@pytest.mark.parametrize(
    "first, second",
    [("1/12", "11/2"), ("INV-2026-1-11", "INV-2026-11-1"), ("A-12", "A1-2")],
)
def test_two_honest_invoices_whose_numbers_look_alike(service, people, first, second):
    """For the contract both have one code. The second is held, says so, and an approver lets it through."""
    people.pay_file(pain([(STEEL, "Steel Ltd", "250.00", first)]))
    file_id = service.upload("ana", "b.xml", pain([(STEEL, "Steel Ltd", "75.00", second)], msg="M2"))
    if people.states(file_id) == [("held", "unclear")]:  # looks like a date: the clerk types the number
        service.set_references("ana", people.lines(file_id)[0]["id"], [(second, "")])
    line = people.lines(file_id)[0]
    assert line["hold"] == "repeat" and first in line["reason"]
    people.signs("carla", "repeat", line["id"])
    people.signs("ben", "approve", service.make_batch("ana", file_id))
    assert people.states(file_id) == [("paid", None)]


def test_an_order_is_used_for_one_account_and_only_by_who_wrote_it(service, people):
    bill(service)
    order = people.order("dora")
    people.sends_link(OTHER, "dora", order)
    with pytest.raises(Problem, match="another account already"):
        people.sends_link(STEEL, "dora", order)
    with pytest.raises(Problem, match="Only the colleague"):
        people.sends_link(OTHER, "carla", order)
    for amount, contact in (("x", REAL), ("5.00", "steel"), ("5.00", "ask Bob"), ("5.00", "")):
        with pytest.raises(Problem):
            service.note_order(people.user("dora"), "Steel Ltd", amount, contact)


@pytest.mark.parametrize(
    "one, other, same",
    [
        ("a@steel.example", "B@Steel.example", True),
        ("a@steel.example", "a@stee1.example", False),
        ("a@gmail.com", "b@gmail.com", False),
        ("a@gmail.com", "A@gmail.com", True),
        ("+31 6 1234 5678", "06-12345678", True),
        ("06 1234 5678", "06 1234 5679", False),
        ("a@steel.example", "06 1234 5678", False),
        ("a@ste\u0435l.example", "a@ste\u0435l.example", False),  # a letter of another alphabet
    ],
)
def test_when_two_contacts_are_the_same(one, other, same):
    assert same_contact(one, other) is same
