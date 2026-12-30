"""Bills that are approved before their day: they wait, and a supplier can be paid now for what it offers itself."""

import time

import pytest
from helpers import BOLT, OTHER, STEEL, pain, sign
from stellar_sdk import Keypair

from bankfile.core import DAY, Problem
from bankfile.web import create_app


def day(more):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + more * DAY))


def bill(service, people):
    """An approved bill of 1000.00 in 60 days, its supplier's link and key."""
    key = Keypair.random()
    service.suppliers.of_account(OTHER, "New BV")
    token = people.sends_link(OTHER, by="carla")
    people.supplier_says(OTHER, token, key)
    data = pain([(OTHER, "New BV", "1000.00", "INV-7")], date=day(60))
    return people.pay_file(data, approvers=("ben",)), token, key


def offer(service, token, key, line, cents):
    request = service.supplier_page.about_bill(token, line, cents)
    return service.supplier_page.signed_bill(token, request["id"], key.public_key, sign(key, request))


def test_a_bill_is_approved_early_and_paid_on_its_day(service, people, monkeypatch):
    file_id, _, key = bill(service, people)
    batch = service.store.one("SELECT * FROM batches")
    assert batch["state"] == "approved" and batch["expires"] > time.time() + 66 * DAY
    service.recover()
    assert people.states(file_id) == [("batched", None)] and service.ledger.holds(key.public_key) == 0
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert people.states(file_id) == [("paid", None)] and service.ledger.holds(key.public_key) == 1000_00


def test_the_supplier_offers_less_and_an_approver_pays_now(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]["id"]
    with pytest.raises(Problem, match="did not offer"):
        people.signs("ben", "early", line)
    offer(service, token, key, line, 900_00)
    offer(service, token, key, line, 950_00)
    assert [b["cents"] for b in service.suppliers.waiting_bills(token)] == [1000_00]
    people.signs("ben", "early", line)
    assert people.states(file_id) == [("paid", None)] and service.ledger.holds(key.public_key) == 950_00
    assert service.store.one("SELECT state FROM batches")["state"] == "done"
    assert [b["cents"] for b in service.suppliers.paid_bills(token)] == [950_00]
    opening, moves = service.books.book_balance()
    assert opening - moves[0]["cents"] == service.ledger.balance()  # so the bank statement closes
    service.books.make_statement("ana")
    later = time.time() + 61 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    again = service.files.upload("ana", "b.xml", pain([(OTHER, "New BV", "1000.00", "INV-7")], msg="M2"))
    assert people.states(again) == [("held", "repeat")] and service.ledger.holds(key.public_key) == 950_00


def test_nobody_else_offers_and_no_offer_is_more_than_the_bill(service, people):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]["id"]
    for cents in (0, -1, 1000_01):
        with pytest.raises(Problem):
            offer(service, token, key, line, cents)
    with pytest.raises(Problem, match="signature"):
        offer(service, token, Keypair.random(), line, 900_00)
    service.suppliers.of_account(BOLT, "Bolt SA")
    other = people.sends_link(BOLT, by="carla")
    with pytest.raises(Problem, match="does not wait"):
        offer(service, other, key, line, 900_00)
    request = service.supplier_page.about_bill(token, line, 900_00)
    with pytest.raises(Problem, match="too old"):
        service.supplier_page.signed_bill(other, request["id"], key.public_key, sign(key, request))
    assert service.batches.offered(line) == 0


def test_a_day_too_far_ahead_waits_without_an_approval(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([(STEEL, "Steel Ltd", "10.00", "INV-7")], date=day(400)))
    assert people.states(file_id) == [("held", "date")]


def test_the_supplier_pays_its_own_supplier_with_the_bill_at_full_value(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line, own = people.lines(file_id)[0]["id"], Keypair.random().public_key
    offer(service, token, key, line, 900_00)
    with pytest.raises(Problem, match="does not accept"):
        service.supplier_page.about_bill(token, line, to=own)
    service.ledger._do_accept_token(None, "", own)
    with pytest.raises(Problem, match="not a Stellar address"):
        service.supplier_page.about_bill(token, line, to="GABC")
    with pytest.raises(Problem, match="At most 1000.00"):
        service.supplier_page.about_bill(token, line, 1000_01, to=own)
    assert pass_on(service, token, key, line, own) == own
    assert service.batches.passed_on(line) == [{"to": own, "cents": 1000_00}] and not service.batches.offered(line)
    with pytest.raises(Problem, match="used up already"):  # all of it is used
        service.supplier_page.about_bill(token, line, to=own)
    with pytest.raises(Problem):
        people.signs("ben", "early", line)
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert people.states(file_id) == [("paid", None)]
    assert (service.ledger.holds(own), service.ledger.holds(key.public_key)) == (1000_00, 0)


def test_the_supplier_pays_two_of_its_own_suppliers_with_one_bill_and_keeps_the_rest(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]["id"]
    first = pass_on(service, token, key, line, cents=600_00)
    with pytest.raises(Problem, match="At most 400.00"):
        pass_on(service, token, key, line, cents=400_01)
    people.signs("ben", "cancel", service.store.one("SELECT * FROM batches")["id"])  # too late: it is agreed
    second = pass_on(service, token, key, line, cents=250_00)
    assert [part["cents"] for part in service.batches.passed_on(line)] == [600_00, 250_00]
    # The two see it on a page of their own, and the company cannot use that money for another bill.
    page = f"/api/part/{people.lines(file_id)[0]['key']}"
    client = create_app(service).test_client()
    seen = client.get(page).json
    assert seen["aside"] and not seen["paid"] and seen["parts"][0] == {"to": first, "cents": 600_00}
    assert client.get(f"/api/part/{'0' * 64}").status_code == 404
    rest = service.ledger.balance() - 850_00
    big = [(OTHER, "New BV", f"{(rest + 1) / 100:.2f}", "INV-8")]
    other = people.lines(people.pay_file(pain(big, msg="M2"), approvers=("ben", "carla")))[0]
    assert other["state"] == "held" and "set aside" in other["reason"]
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert people.states(file_id) == [("paid", None)]
    assert [service.ledger.holds(who) for who in (first, second, key.public_key)] == [600_00, 250_00, 150_00]


def pass_on(service, token, key, line, own="", cents=0):
    own = own or Keypair.random().public_key
    service.ledger._do_accept_token(None, "", own)
    request = service.supplier_page.about_bill(token, line, cents, to=own)
    service.supplier_page.signed_bill(token, request["id"], key.public_key, sign(key, request))
    return own


@pytest.mark.parametrize("what", ["the supplier moves", "an approver cancels", "an approver leaves"])
def test_whoever_took_the_bill_is_paid_whatever_happens_after(service, people, monkeypatch, what):
    file_id, token, key = bill(service, people)
    own = pass_on(service, token, key, people.lines(file_id)[0]["id"])
    batch, db = service.store.one("SELECT * FROM batches"), service.ledger.db
    if what == "the supplier moves":
        db.execute("UPDATE payee SET address=? WHERE address=?", (Keypair.random().public_key, key.public_key))
    elif what == "an approver cancels":
        people.signs("ben", "cancel", batch["id"])
    else:
        monkeypatch.setattr(service.ledger, "approvers", lambda: ())
    service.recover()
    assert people.states(file_id) == [("batched", None)] and service.ledger.holds(own) == 0
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert people.states(file_id) == [("paid", None)]
    assert (service.ledger.holds(own), service.ledger.holds(key.public_key)) == (1000_00, 0)
