"""Bills that are approved before their day: they wait, and a supplier can be paid now for what it offers itself."""

import base64
import time
from datetime import datetime, timedelta, timezone

import pytest
from helpers import BOLT, OTHER, STEEL, pain, sign
from stellar_sdk import Keypair

from bankfile.core import DAY, Problem
from bankfile.web import create_app


def day(more):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + more * DAY))


def bill(service, people, amount="1000.00"):
    """An approved bill in 60 days, its supplier's link and key."""
    key = Keypair.random()
    service.suppliers.of_account(OTHER, "New BV")
    token = people.sends_link(OTHER, by="carla")
    people.supplier_says(OTHER, token, key)
    for who in ("ben", "carla"):
        people.signs(who, "allow", f"{OTHER}|500000")
    data = pain([(OTHER, "New BV", amount, "INV-7")], date=day(60))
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
    assert service.batches.passed_on(line) == [{"to": own, "cents": 1000_00, "tx": "", "locked": True}]
    assert not service.batches.offered(line)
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
    second = pass_on(service, token, key, line, cents=250_00)
    assert {part["to"]: part["cents"] for part in service.batches.passed_on(line)} == {first: 600_00, second: 250_00}
    # The two see it on a page of their own, and the company cannot use that money for another bill.
    page = f"/api/part/{people.lines(file_id)[0]['key']}"
    client = create_app(service).test_client()
    seen = client.get(page).json
    assert seen["aside"] == {first: 600_00, second: 250_00} and not seen["paid"]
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
    seen = client.get(page).json
    assert not seen["aside"] and {part["to"]: part["cents"] for part in seen["paid"]} == {first: 600_00, second: 250_00}


def hand_on(service, line, owner, to, cents):
    """The firm that has a part pays with it, on its own page."""
    page = f"/api/part/{line['key']}"
    client = create_app(service).test_client()
    asked = client.post(f"{page}/pass", json={"address": owner.public_key, "to": to, "cents": cents})
    if asked.status_code != 200:
        return asked.text
    said = base64.b64encode(sign(owner, asked.json)).decode()
    return client.post(
        f"{page}/signed", json={"id": asked.json["id"], "address": owner.public_key, "signature": said}
    ).json


def wallet(service):
    key = Keypair.random()
    service.ledger._do_accept_token(None, "", key.public_key)
    return key


def test_one_bill_pays_three_companies_in_a_row(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line, ore, mine, crane = people.lines(file_id)[0], *(wallet(service) for _ in range(3))
    pass_on(service, token, key, line["id"], ore.public_key, 500_00)
    assert hand_on(service, line, ore, mine.public_key, 300_00) == {"tx": ""}
    assert "not a Stellar address" in hand_on(service, line, mine, "GABC", 1)
    assert hand_on(service, line, mine, crane.public_key, 300_00) == {"tx": ""}
    refused = hand_on(service, line, mine, crane.public_key, 1)  # it has nothing left
    assert "used up already" in refused
    parts = {part["to"]: part["cents"] for part in service.batches.passed_on(line["id"])}
    assert parts == {ore.public_key: 200_00, crane.public_key: 300_00}
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    has = [service.ledger.holds(who.public_key) for who in (ore, mine, crane, key)]
    assert has == [200_00, 0, 300_00, 500_00]


@pytest.mark.parametrize("why", ["no money for the rest", "a pause that lasts"])
def test_a_part_is_paid_when_the_rest_of_the_bill_is_not(service, people, monkeypatch, why):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]
    own = pass_on(service, token, key, line["id"], cents=250_00)
    if why == "a pause that lasts":
        people.signs("ben", "pause")
    else:
        service.ledger.db.execute("UPDATE received SET units=?", (300_00 * 100_000,))
    service.store.put("opened", True)
    start = time.time()
    monkeypatch.setattr(time, "time", lambda: start + 61 * DAY)
    service.recover()
    if why == "a pause that lasts":
        assert service.ledger.holds(own) == 0
        monkeypatch.setattr(time, "time", lambda: start + 68 * DAY)
        service.recover()
    assert (service.ledger.holds(own), service.ledger.holds(key.public_key)) == (250_00, 0)
    moves = service.books.book_balance()[1]
    assert [move["cents"] for move in moves] == [250_00]
    if why == "a pause that lasts":  # the rest comes when two people start again, and the statement still closes
        service.books.make_statement("ana")
        people.signs("ben", "resume")
        people.signs("carla", "resume")
        service.recover()
        assert (service.ledger.holds(own), service.ledger.holds(key.public_key)) == (250_00, 750_00)
        service.books.make_statement("ana")
        assert [bill["cents"] for bill in service.suppliers.paid_bills(token)] == [1000_00]


def test_two_approvers_say_how_much_may_be_set_aside(service, people):
    key = Keypair.random()
    service.suppliers.of_account(OTHER, "New BV")
    token = people.sends_link(OTHER, by="carla")
    people.supplier_says(OTHER, token, key)
    file_id = people.pay_file(pain([(OTHER, "New BV", "1000.00", "INV-7")], date=day(60)), approvers=("ben",))
    line = people.lines(file_id)[0]["id"]
    with pytest.raises(Problem, match="at most 0.00"):
        pass_on(service, token, key, line, cents=1)
    people.signs("ben", "allow", f"{OTHER}|40000")
    (seen,) = service.batches.limits()
    assert (seen["name"], seen["most"], seen["asked"]) == ("New BV", 0, {"cents": 400_00, "who": "ben"})
    with pytest.raises(Problem, match="different approver"):
        people.signs("ben", "allow", f"{OTHER}|40000")
    people.signs("carla", "allow", f"{OTHER}|40000")
    assert service.batches.room(line) == 400_00 and not service.batches.limits()[0]["asked"]
    pass_on(service, token, key, line, cents=300_00)
    with pytest.raises(Problem, match="at most 100.00"):
        pass_on(service, token, key, line, cents=100_01)
    people.signs("ben", "allow", f"{OTHER}|0")  # one is enough to end it
    assert service.batches.room(line) == 0 and service.ledger.all_aside() == 300_00


def test_one_supplier_never_uses_what_is_kept_for_another(service, people):
    first, token, key = bill(service, people)
    people.signs("ben", "allow", f"{OTHER}|80000")
    crane, own = "NL91ABNA0417164300", Keypair.random()
    service.suppliers.of_account(crane, "Crane BV")
    other = people.sends_link(crane, by="carla")
    people.supplier_says(crane, other, own)
    second = people.pay_file(
        pain([(crane, "Crane BV", "100.00", "INV-8")], msg="M2", date=day(60)), approvers=("ben", "carla")
    )
    lines = [people.lines(file_id)[0]["id"] for file_id in (first, second)]
    pass_on(service, token, key, lines[0], cents=800_00)
    with pytest.raises(Problem, match="at most 0.00"):  # nobody allowed anything for it yet
        pass_on(service, other, own, lines[1])
    for who in ("ben", "carla"):
        people.signs(who, "allow", f"{crane}|10000")
    pass_on(service, other, own, lines[1])
    with pytest.raises(Problem, match="at most 0.00"):
        pass_on(service, token, key, lines[0], cents=100_00)
    assert [(s["name"], s["now"], s["most"]) for s in service.batches.limits()] == [
        ("Crane BV", 100_00, 100_00),
        ("New BV", 800_00, 800_00),
    ]


def pass_on(service, token, key, line, own="", cents=0, waits=False):
    own = own or Keypair.random().public_key
    service.ledger._do_accept_token(None, "", own)
    request = service.supplier_page.about_bill(token, line, cents, own, waits)
    service.supplier_page.signed_bill(token, request["id"], key.public_key, sign(key, request))
    return own


@pytest.mark.parametrize("what", ["the supplier moves", "an approver leaves"])
def test_whoever_took_the_bill_is_paid_whatever_happens_after(service, people, monkeypatch, what):
    file_id, token, key = bill(service, people)
    own = pass_on(service, token, key, people.lines(file_id)[0]["id"])
    db = service.ledger.db
    if what == "the supplier moves":
        db.execute("UPDATE payee SET address=? WHERE address=?", (Keypair.random().public_key, key.public_key))
    else:
        monkeypatch.setattr(service.ledger, "approvers", lambda: ())
    service.recover()
    assert people.states(file_id) == [("batched", None)] and service.ledger.holds(own) == 0
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert people.states(file_id) == [("paid", None)]
    assert (service.ledger.holds(own), service.ledger.holds(key.public_key)) == (1000_00, 0)


@pytest.mark.parametrize("again", [False, True])
def test_after_a_cancel_only_the_locked_part_is_paid(service, people, monkeypatch, again):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]
    own = pass_on(service, token, key, line["id"], cents=250_00)
    people.signs("ben", "cancel", service.store.one("SELECT * FROM batches")["id"])
    assert people.lines(file_id)[0]["state"] == "ready"  # it can be approved again, or not
    with pytest.raises(Problem, match="does not wait"):
        pass_on(service, token, key, line["id"], cents=100_00)
    if again:
        service.batches.send_ready()
        for who in ("ben", "carla"):
            batch = service.store.one("SELECT * FROM batches ORDER BY id DESC")
            if batch["state"] == "waiting":
                people.signs(who, "approve", batch["id"])
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert (service.ledger.holds(own), service.ledger.holds(key.public_key)) == (250_00, 750_00 * again)
    opening, moves = service.books.book_balance()
    assert opening - sum(move["cents"] for move in moves) == service.ledger.balance()


def spend_all_but(service, cents):
    units = "UPDATE received SET units=units-? WHERE id=1"
    service.ledger.db.execute(units, ((service.ledger.balance() - cents) * 100_000,))


def test_a_part_waits_until_a_customer_pays_and_the_whole_chain_is_locked_then(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line, ore, mine = people.lines(file_id)[0], wallet(service), wallet(service)
    spend_all_but(service, 100_00)
    with pytest.raises(Problem, match="not enough money"):
        pass_on(service, token, key, line["id"], ore.public_key, 600_00)
    pass_on(service, token, key, line["id"], ore.public_key, 600_00, waits=True)
    hand_on(service, line, ore, mine.public_key, 250_00)
    client = create_app(service).test_client()
    page = f"/api/part/{line['key']}"
    seen = client.get(page).json
    assert seen["aside"] == {ore.public_key: 350_00, mine.public_key: 250_00} and not seen["locked"]
    service.recover()
    assert service.ledger.all_aside() == 0 and not service.batches.promised(line["batch_id"])
    (known,) = service.batches.to_lock()
    assert (known["days"], known["cents"], known["locked"]) == (60, 1000_00, 0)
    service.ledger.deposit(500_00)
    service.recover()
    assert service.ledger.all_aside() == 600_00 and client.get(page).json["locked"]
    assert service.batches.to_lock()[0]["locked"] == 600_00
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()  # there is no money for the supplier's own 400.00
    has = [service.ledger.holds(who.public_key) for who in (ore, mine, key)]
    assert has == [350_00, 250_00, 0]


def test_the_days_and_amounts_in_is_it_for_you(service, people, monkeypatch):
    """docs/is-it-for-you.md: 800 due on day 60, a customer pays on day 20, and 700 is locked for 40 days."""
    file_id, token, key = bill(service, people, "800.00")
    line, ore, mine = people.lines(file_id)[0], wallet(service), wallet(service)
    spend_all_but(service, 100_00)
    pass_on(service, token, key, line["id"], ore.public_key, 700_00, waits=True)
    hand_on(service, line, ore, mine.public_key, 250_00)
    start = time.time()

    def on(number):
        monkeypatch.setattr(time, "time", lambda: start + number * DAY)
        service.recover()
        has = [service.ledger.holds(who.public_key) for who in (ore, mine, key)]
        return service.ledger.all_aside(), service.ledger.balance(), has

    assert on(19) == (0, 100_00, [0, 0, 0])
    service.ledger.deposit(700_00)  # the customer pays
    assert on(20) == (700_00, 800_00, [0, 0, 0])
    assert service.batches.to_lock()[0]["days"] == 40
    assert on(59) == (700_00, 800_00, [0, 0, 0])
    assert on(60) == (0, 0, [450_00, 250_00, 100_00])


def test_a_part_that_waits_ends_with_the_approval(service, people):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]
    spend_all_but(service, 100_00)
    pass_on(service, token, key, line["id"], cents=600_00, waits=True)
    people.signs("ben", "cancel", service.store.one("SELECT * FROM batches")["id"])
    assert service.batches.passed_on(line["id"]) == []
    service.ledger.deposit(5000_00)
    service.recover()
    assert service.ledger.all_aside() == 0


def test_the_same_list_approved_again_brings_back_no_old_offer_and_no_old_part(service, people):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]
    batch = service.store.one("SELECT * FROM batches")
    spend_all_but(service, 100_00)
    offer(service, token, key, line["id"], 300_00)
    pass_on(service, token, key, line["id"], cents=500_00, waits=True)
    people.signs("ben", "cancel", batch["id"])
    service.batches.send_ready()
    again = service.store.one("SELECT * FROM batches ORDER BY id DESC")
    assert again["root"] == batch["root"]
    for who in ("ben", "carla"):
        if service.batches.get(again["id"])["state"] == "waiting":
            people.signs(who, "approve", again["id"])
    service.ledger.deposit(5000_00)
    service.recover()
    assert service.ledger.all_aside() == 0 and service.ledger.set_aside(bytes.fromhex(line["key"])) is None
    assert service.batches.passed_on(line["id"]) == [] and service.batches.offered(line["id"]) == 0
    service.store.put(f"offer {line['id']}", 300_00)  # a changed server still claims the old offer
    with pytest.raises(Problem, match="did not offer"):
        people.signs("ben", "early", line["id"])


def test_a_bill_of_a_later_hour_today_can_be_allowed_too(service, people):
    soon = datetime.now(timezone.utc) + timedelta(minutes=4)
    file = pain([(OTHER, "New BV", "5.00", "INV-8")], msg="M3", version="09")
    file = file.replace(b"<Dt>2026-01-02</Dt>", f"<DtTm>{soon:%Y-%m-%dT%H:%M:%SZ}</DtTm>".encode())
    assert b"DtTm>" + f"{soon:%Y}".encode() in file
    service.suppliers.of_account(OTHER, "New BV")
    people.supplier_says(OTHER, people.sends_link(OTHER, by="carla"), Keypair.random())
    people.pay_file(file, approvers=("ben",))
    (seen,) = service.batches.limits()
    assert [(bill["cents"], bill["days"]) for bill in seen["bills"]] == [(5_00, 1)]


def test_a_bill_whose_hour_comes_during_a_round_is_paid_whole_and_not_part_by_part(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line, ore, mine = people.lines(file_id)[0], wallet(service), wallet(service)
    pass_on(service, token, key, line["id"], ore.public_key, 600_00)
    hand_on(service, line, ore, mine.public_key, 250_00)
    start, alone = time.time(), []
    monkeypatch.setattr(time, "time", lambda: start + 60 * DAY)
    lock_parts, pay_part = service.paying.lock_parts, service.paying._pay_part
    by_now = service.paying._by_now
    # The round looks at whole bills a moment before the hour, and at the parts a moment after it.
    monkeypatch.setattr(service.paying, "_by_now", lambda: "2000-01-01")
    monkeypatch.setattr(
        service.paying, "lock_parts", lambda: (setattr(service.paying, "_by_now", by_now), lock_parts())[1]
    )
    monkeypatch.setattr(service.paying, "_pay_part", lambda *part: (alone.append(part), pay_part(*part)))
    service.recover()
    has = [service.ledger.holds(who.public_key) for who in (ore, mine, key)]
    assert (has, alone) == ([350_00, 250_00, 400_00], [])
    assert people.states(file_id) == [("paid", None)]
