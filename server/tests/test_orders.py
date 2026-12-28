"""Bills of thieves, and honest suppliers whom nobody paid before. Each attack ends with the thief's wallet empty."""

import time

import pytest
from helpers import OTHER, STEEL, coded, pain, sign
from stellar_sdk import Keypair

from bankfile.service import Problem

REAL, FALSE = (
    "office@steel.example",
    "office@stee1-billing.example",
)  # the contact of the order, and the one on the bill


def bill(service, name="Steel Ltd", amount="900.00", number="INV-9", who="ana"):
    """A file with a bill that asks for money to an account that nobody here has paid. `who` may have changed it by hand."""
    return service.files.upload(who, f"{number}.xml", pain([(OTHER, name, amount, number)], msg=number))


def try_to_pay(service, people, file_id):
    """Whatever anybody can do about the file without the check: release, batch, approve. Returns the line's state."""
    line = people.lines(file_id)[0]
    if line["hold"] == "doubt":
        service.releasing.clear_doubt(
            people.user("ben"), line["id"], "I called the number on the bill, he says it is right"
        )
    with pytest.raises(Problem, match="No line"):
        service.batches.make("ana", file_id)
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
    payee = bytes.fromhex(service.suppliers.get(OTHER)["payee_hash"])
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
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    assert service.ledger.holds(supplier.public_key) == 90_000 and not service.ledger.holds(thief.public_key)


def test_colleagues_who_take_the_contact_from_the_bill(service, people):
    """Nobody wrote the order down. Afterwards everybody copies the contact out of the bill."""
    file_id = bill(service)
    for name in ("dora", "ana", "ben", "carla"):
        with pytest.raises(Problem, match="after the bill came"):
            people.sends_link(OTHER, name, people.order(name, contact=FALSE, first=False))
    assert try_to_pay(service, people, file_id) == ("held", "supplier")


def test_a_second_bill_from_another_account_does_not_make_the_order_older(service, people):
    """The colleague copies the contact from the first false bill. The thief hears nothing and sends a second one."""
    service.files.upload(
        "ana", "first.xml", pain([("BE85735556927306", "Stee1 Limited", "900.00", "INV-8")], msg="INV-8")
    )
    order = people.order("dora", contact=FALSE, first=False)
    file_id = bill(service)
    with pytest.raises(Problem, match="after the bill came"):
        people.sends_link(OTHER, "dora", order)
    assert try_to_pay(service, people, file_id) == ("held", "supplier")


def test_a_supplier_who_lost_the_old_account(service, people):
    """ "We lost our old wallet, pay us here": nobody can say so but who gets a new link at the contact of the order."""
    steel, thief, payee = Keypair.random(), Keypair.random(), bytes.fromhex(service.suppliers.get(STEEL)["payee_hash"])
    token = people.sends_link(STEEL, "dora", people.order("dora", contact=REAL))
    wrong = coded(service, thief, STEEL, thief.public_key)
    request = service.supplier_page.next(token, thief.public_key, wrong, True)  # a wallet must first take the token
    service.supplier_page.signed(token, request["id"], thief.public_key, sign(thief, request))
    with pytest.raises(Problem, match="link that the company sent"):
        service.supplier_page.next(token, thief.public_key, wrong, True)
    people.supplier_says(STEEL, token, steel, lost=True)
    time.sleep(1.1)
    service.recover()
    assert service.ledger.payee(payee) == steel.public_key
    people.pay_file(pain([(STEEL, "Steel Ltd", "30.00", "INV-30")]))
    assert service.ledger.holds(steel.public_key) == 3_000


def test_an_honest_new_supplier_without_a_public_contact(service, people):
    """A craftsman with only a mobile telephone. Dora wrote the order down when she ordered, so she asks nobody."""
    order, file_id = people.order("dora", "J. Smit", contact="06 1234 5678"), bill(service, "J. Smit")
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), Keypair.random())
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    assert people.states(file_id) == [("paid", None)]


@pytest.mark.parametrize(
    "first, second",
    [("1/12", "11/2"), ("INV-2026-1-11", "INV-2026-11-1"), ("A-12", "A1-2")],
)
def test_two_honest_invoices_whose_numbers_look_alike(service, people, first, second):
    """For the contract both have one code. The second is held, says so, and an approver lets it through."""
    people.pay_file(pain([(STEEL, "Steel Ltd", "250.00", first)]))
    file_id = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel Ltd", "75.00", second)], msg="M2"))
    if people.states(file_id) == [("held", "unclear")]:  # looks like a date: the clerk types the number
        service.releasing.set_references("ana", people.lines(file_id)[0]["id"], [(second, "")])
    line = people.lines(file_id)[0]
    assert line["hold"] == "repeat" and first in line["reason"]
    people.signs("carla", "repeat", line["id"])
    people.signs("ben", "approve", service.batches.make("ana", file_id))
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
            service.orders.note(people.user("dora"), "Steel Ltd", amount, contact)


def test_a_bill_whose_supplier_has_a_link_waits_for_the_supplier(service, people):
    """Nobody is asked again who ordered, until the link is too old. Then the same order gives a new one."""
    file_id, order = bill(service), people.order("dora")
    assert [s["id"] for s in service.orders.unknown_accounts()] == [OTHER]
    people.sends_link(OTHER, "dora", order)
    service.judging.check_lines()
    assert not service.orders.unknown_accounts() and "private link" in people.lines(file_id)[0]["reason"]
    service.store.run("UPDATE invites SET expires=1")
    assert service.orders.unknown_accounts()
    people.supplier_says(OTHER, people.sends_link(OTHER, "dora", order), Keypair.random())


def test_a_second_account_of_a_supplier_keeps_one_identity(service, people):
    """The contact of the order is paid already. So the new account joins that supplier, the contract knows its invoices,
    and the money goes where the supplier said before, whatever account a bill names."""
    known, wallet = f"{STEEL}@supplier.example", service.suppliers.get(STEEL)["address"]
    people.pay_file(pain([(STEEL, "Steel Ltd", "60.00", "INV-778")]))
    order, file_id = (
        people.order("dora", "Steel Limited", contact=known),
        bill(service, "Steel Limited", "60.50", "INV-778"),
    )
    with pytest.raises(Problem, match="pays this supplier already"):
        people.sends_link(OTHER, "dora", order)
    assert service.orders.known(service.orders.own(people.user("dora"), order), OTHER) == STEEL
    service.supplier_page.attach_account("dora", OTHER, STEEL)
    line = people.lines(file_id)[0]
    assert (line["state"], line["hold"]) == ("held", "repeat")
    assert service.ledger.paid(bytes.fromhex(line["key"])).count == 1
    people.pay_file(pain([(OTHER, "Steel Limited", "40.00", "INV-779")], msg="M3"))
    assert service.ledger.holds(wallet) == 10_000


def test_two_suppliers_with_one_contact_stay_two(service, people):
    order = people.order("dora", "Van Dam Cleaning", contact=f"{STEEL}@supplier.example")
    bill(service, "Van Dam Cleaning")
    assert people.sends_link(OTHER, "dora", order)
