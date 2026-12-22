"""Who may approve, and how much one person may approve alone."""

import time

import pytest
from helpers import STEEL, pain, sign
from stellar_sdk import Keypair

from bankfile.ledger import LedgerRefused
from bankfile.service import Problem


def file_of(service, amount, number):
    return service.upload(
        "ana", f"{number}.xml", pain([(STEEL, "Steel Ltd", amount, f"INV-{number}")], msg=f"M{number}")
    )


def needed(service, batch):
    return service.read_batch(batch)["approvals_needed"]


def test_small_batches_add_up_to_the_limit_for_one_person(service, people):
    batches = [
        service.make_batch("ana", file_of(service, amount, n))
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
    ben, dora = people.keys["ben"].public_key, people.add("dora")
    waiting = service.make_batch("ana", file_of(service, "2000.00", 1))
    people.signs("ben", "approve", waiting)
    change = f"{ben}>{dora}"
    with pytest.raises(Problem, match="not an approver"):
        people.signs("dora", "approve", waiting)
    people.signs("carla", "approver_request", change)
    assert [c.ready_at for _, _, c in service.approver_changes()] == [None]
    with pytest.raises(Problem, match="different approver"):
        people.signs("carla", "approver_request", change)
    people.signs("ben", "approver_request", change)
    with pytest.raises(Problem, match="waiting time"):
        people.signs("dora", "approver_apply", change)
    time.sleep(1.1)
    with pytest.raises(Problem, match="new approver must sign"):
        people.signs("carla", "approver_apply", change)
    people.signs("dora", "approver_apply", change)
    assert set(service.ledger.approvers()) == {people.keys["carla"].public_key, dora} and not service.approver_changes()

    # Ben's approval counts no more: Carla and Dora must both sign, and Ben can do nothing.
    assert not service.store.all("SELECT * FROM approvals")
    with pytest.raises(Problem, match="not an approver"):
        people.signs("ben", "pause")
    people.signs("carla", "approve", waiting)
    assert people.states(1) == [("batched", None)]
    people.signs("dora", "approve", waiting)
    assert people.states(1) == [("paid", None)]
    with pytest.raises(Problem, match="cannot be used"):
        people.signs("carla", "approver_request", f">{ben}")


def test_an_approved_batch_waits_again_when_its_approver_leaves(service, people):
    service.pay_soon = lambda _: None  # the payment is slow
    ben, dora = people.keys["ben"].public_key, people.add("dora")
    batch = service.make_batch("ana", file_of(service, "100.00", 1))
    people.signs("ben", "approve", batch)
    assert service._batch(batch)["state"] == "approved"
    for name in ("ben", "carla"):
        people.signs(name, "approver_request", f"{ben}>{dora}")
    time.sleep(1.1)
    people.signs("dora", "approver_apply", f"{ben}>{dora}")
    assert service._batch(batch)["state"] == "waiting"
    service.pay(batch)
    assert people.states(1) == [("batched", None)]


def test_removing_needs_three_and_a_change_can_be_stopped(service, people):
    ben, dora = people.keys["ben"].public_key, people.add("dora")
    with pytest.raises(Problem, match="two approvers must remain"):
        people.signs("carla", "approver_request", f"{ben}>")
    for name in ("ben", "carla"):
        people.signs(name, "approver_request", f">{dora}")
    time.sleep(1.1)
    people.signs("dora", "approver_apply", f">{dora}")
    people.signs("carla", "approver_request", f"{ben}>")
    with pytest.raises(Problem, match="different approver"):
        people.signs("ben", "approver_cancel", f"{ben}>")
    people.signs("dora", "approver_cancel", f"{ben}>")
    assert not service.approver_changes()
    for name in ("carla", "dora"):
        people.signs(name, "approver_request", f"{ben}>")
    time.sleep(1.1)
    service.recover()  # nobody new joins, so the server can finish it
    assert ben not in service.ledger.approvers() and len(service.ledger.approvers()) == 2


def test_who_linked_a_supplier_cannot_pay_it_alone(service, people):
    """Otherwise one person could link an own wallet and pay it. The person is told before signing."""
    first, second = (
        service.make_batch("ana", file_of(service, amount, n)) for n, amount in enumerate(("20.00", "30.00"), 1)
    )
    assert "another approver must sign" in service.begin(people.user("carla"), "approve", first)["notice"]
    assert service.begin(people.user("ben"), "approve", first)["notice"] == ""
    people.signs("ben", "approve", first)
    assert people.states(1) == [("paid", None)]
    people.signs("carla", "approve", second)
    assert people.states(2) == [("batched", None)] and needed(service, second) == 2
    lines = list(service._batch_lines(second).values())
    with pytest.raises(LedgerRefused, match="cannot pay it alone"):  # a server that asks all the same is refused
        service.ledger.prepare_pay(bytes.fromhex(service._batch(second)["root"]), lines, lines)
    people.signs("ben", "approve", second)
    assert people.states(2) == [("paid", None)]


def test_after_two_approvers_chose_the_address_nobody_is_its_linker(service, people):
    payee = bytes.fromhex(service._supplier(STEEL)["payee_hash"])
    assert service.ledger.linked_by(payee) == people.keys["carla"].public_key
    token, new = service.invite(people.user("ben"), STEEL), Keypair.random()
    request = service.supplier_next(token, new.public_key)
    service.supplier_signed(token, request["id"], new.public_key, sign(new, request))
    service.supplier_next(token, new.public_key)
    service.supplier_lost_wallet(token)
    for name in ("ben", "carla"):
        people.signs(name, "request_change", STEEL)
    time.sleep(1.1)
    service.recover()
    assert (service.ledger.payee(payee), service.ledger.linked_by(payee)) == (new.public_key, None)
