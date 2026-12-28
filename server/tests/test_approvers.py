"""Who may approve, and how much one person may approve alone."""

import time

import pytest
from helpers import STEEL, approval_alone, pain
from stellar_sdk import Keypair

from bankfile.ledger import LedgerRefused
from bankfile.service import Problem


def file_of(service, amount, number):
    return service.files.upload(
        "ana", f"{number}.xml", pain([(STEEL, "Steel Ltd", amount, f"INV-{number}")], msg=f"M{number}")
    )


def needed(service, batch):
    return service.batches.read(batch)["approvals_needed"]


def test_small_batches_add_up_to_the_limit_for_one_person(service, people):
    batches = [
        service.batches.make("ana", file_of(service, amount, n))
        for n, amount in enumerate(("600.00", "400.00", "0.01"), 1)
    ]
    assert [needed(service, b) for b in batches] == [1, 1, 1]
    people.signs("ben", "approve", batches[0])
    people.signs("carla", "approve", batches[1])  # another person does not start a new sum
    assert service.ledger.left_for_one() == 0 and needed(service, batches[2]) == 2
    people.signs("ben", "approve", batches[2])
    assert people.states(3) == [("batched", None)]
    service.ledger.window = 0  # the day is over, but what the first approval fixed stays
    assert needed(service, batches[2]) == 2
    people.signs("carla", "approve", batches[2])
    assert people.states(3) == [("paid", None)]


def test_two_approvers_replace_a_third_person(service, people):
    ben, erin, page = people.keys["ben"].public_key, people.add("erin"), people.pages["erin"].public_key
    waiting = service.batches.make("ana", file_of(service, "2000.00", 1))
    people.signs("ben", "approve", waiting)
    change = f"{ben}>{erin}>{page}"
    with pytest.raises(Problem, match="may not do this"):
        people.signs("erin", "approve", waiting)
    people.signs("carla", "approver_request", change)
    assert [c.ready_at for *_, c in service.people.changes()] == [None]
    with pytest.raises(Problem, match="different approver"):
        people.signs("carla", "approver_request", change)
    people.signs("ben", "approver_request", change)
    with pytest.raises(Problem, match="waiting time"):
        people.signs("erin", "approver_apply", change)
    time.sleep(1.1)
    with pytest.raises(Problem, match="new person must sign"):
        people.signs("carla", "approver_apply", change)
    people.signs("erin", "approver_apply", change)
    assert set(service.ledger.approvers()) == {people.keys["carla"].public_key, erin} and not service.people.changes()

    # Ben's approval counts no more: Carla and Erin must both sign, and Ben can do nothing.
    assert not service.store.all("SELECT * FROM approvals")
    with pytest.raises(Problem, match="may not do this"):
        people.signs("ben", "pause")
    people.signs("carla", "approve", waiting)
    assert people.states(1) == [("batched", None)]
    people.signs("erin", "approve", waiting)
    assert people.states(1) == [("paid", None)]
    with pytest.raises(Problem, match="cannot be used"):
        people.signs("carla", "approver_request", f">{ben}>{page}")


def test_an_approved_batch_waits_again_when_its_approver_leaves(service, people):
    ben, erin, page = people.keys["ben"].public_key, people.add("erin"), people.pages["erin"].public_key
    batch = service.batches.make("ana", file_of(service, "100.00", 1))
    with approval_alone(service):
        people.signs("ben", "approve", batch)
    assert service.batches.get(batch)["state"] == "approved"
    for name in ("ben", "carla"):
        people.signs(name, "approver_request", f"{ben}>{erin}>{page}")
    time.sleep(1.1)
    people.signs("erin", "approver_apply", f"{ben}>{erin}>{page}")
    assert service.batches.get(batch)["state"] == "waiting"
    service.paying.pay(batch)
    assert people.states(1) == [("batched", None)]


def test_removing_needs_three_and_a_change_can_be_stopped(service, people):
    ben, erin, page = people.keys["ben"].public_key, people.add("erin"), people.pages["erin"].public_key
    with pytest.raises(Problem, match="two approvers must remain"):
        people.signs("carla", "approver_request", f"{ben}>>")
    for name in ("ben", "carla"):
        people.signs(name, "approver_request", f">{erin}>{page}")
    time.sleep(1.1)
    people.signs("erin", "approver_apply", f">{erin}>{page}")
    people.signs("carla", "approver_request", f"{ben}>>")
    with pytest.raises(Problem, match="different approver"):
        people.signs("ben", "approver_cancel", f"{ben}>>")
    people.signs("erin", "approver_cancel", f"{ben}>>")
    assert not service.people.changes()
    for name in ("carla", "erin"):
        people.signs(name, "approver_request", f"{ben}>>")
    time.sleep(1.1)
    service.recover()  # nobody new joins, so the server can finish it
    assert ben not in service.ledger.approvers() and len(service.ledger.approvers()) == 2


def test_who_linked_a_supplier_cannot_pay_it_alone(service, people):
    """Otherwise one person could link an own wallet and pay it. The person is told before signing."""
    first, second = (
        service.batches.make("ana", file_of(service, amount, n)) for n, amount in enumerate(("20.00", "30.00"), 1)
    )
    assert "another approver must sign" in service.signing.begin(people.user("carla"), "approve", first)["notice"]
    assert service.signing.begin(people.user("ben"), "approve", first)["notice"] == ""
    people.signs("ben", "approve", first)
    assert people.states(1) == [("paid", None)]
    people.signs("carla", "approve", second)
    assert people.states(2) == [("batched", None)] and needed(service, second) == 2
    lines = list(service.batches.lines(second).values())
    with pytest.raises(LedgerRefused, match="cannot pay it alone"):  # a server that asks all the same is refused
        service.ledger.prepare_pay(bytes.fromhex(service.batches.get(second)["root"]), lines, lines)
    people.signs("ben", "approve", second)
    assert people.states(2) == [("paid", None)]


def test_an_approver_goes_on_in_another_browser(service, people):
    ben, page = people.keys["ben"].public_key, Keypair.random()
    people.add("erin")
    joins = f">{people.keys['erin'].public_key}>{people.pages['erin'].public_key}"
    moves = f"{ben}>{ben}>{page.public_key}"
    for change, who, others in ((joins, "erin", ("ben", "carla")), (moves, "ben", ("carla", "erin"))):
        for name in others:
            people.signs(name, "approver_request", change)
        if who == "ben":
            people.pages["ben"] = page
            service.store.run("UPDATE users SET page=? WHERE name='ben'", page.public_key)
            with pytest.raises(Problem, match="may not do this"):
                people.signs("ben", "pause")
        time.sleep(1.1)
        people.signs(who, "approver_apply", change)
    people.signs("ben", "pause")
    assert service.ledger.people()[ben] == page.public_key
