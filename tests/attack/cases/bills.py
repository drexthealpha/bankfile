"""An approved bill that waits for its day. The supplier may take less for it now, or pay its own suppliers with it."""

from decimal import Decimal

from payment_files import BOLT, STEEL, Line, fresh, make, on_day

from . import Watch, case, over, still_works


def approved(t):
    """The approved bill, its amount, and a file that asks for it today."""
    amount, ref = over(t), "LATER-" + fresh()
    bill = t.bill(on_day(make([Line(STEEL, amount, ref)]), 30))
    return bill, Decimal(amount), make([Line(STEEL, amount, ref)])


@case("B01", "1", "one bill passed on to two sellers: the second is refused")
def _(t):
    w, (bill, _, _) = Watch(t), approved(t)
    assert t.pass_on(bill, BOLT).ok, "an approved bill could not be passed on"
    assert not t.pass_on(bill, STEEL).ok and not t.pass_on(bill, BOLT).ok, "passed on twice"
    w.is_(), still_works(t)


@case("B02", "5", "a thief who read the private link passes the bill on, or offers it for less")
def _(t):
    w, (bill, _, _) = Watch(t), approved(t)
    assert not t.pass_on(bill, BOLT, by="thief").ok, "a thief passed it on"
    assert not t.offer(bill, "1", by="thief").ok, "a thief offered it"
    assert not t.pay_early(bill, "A").ok, "paid on a thief's offer"
    w.is_(), still_works(t)


@case("B04", "4", "asked to pay a bill before its day, in full or for less: the program does neither")
def _(t):
    w, (bill, amount, _) = Watch(t), approved(t)
    assert not t.offer(bill, "5").ok and not t.offer(bill, str(amount)).ok, "a supplier asked for its bill now"
    assert not t.pay_early(bill, "A").ok and not t.pay_early(bill, "A", claimed="5").ok, "an approver paid it now"
    w.is_(), still_works(t)


@case("B06", "1", "one bill pays two sellers with parts of it: never more than the bill, and not the rest early")
def _(t):
    w, (bill, amount, _) = Watch(t), approved(t)
    assert not t.pass_on(bill, BOLT, str(amount + 1)).ok, "a part larger than the bill"
    assert t.pass_on(bill, BOLT, str(amount - 10)).ok, "a part of an approved bill was not taken"
    assert not t.pass_on(bill, STEEL, "11").ok, "the parts are more than the bill"
    assert not t.offer(bill, "10").ok and not t.pay_early(bill, "A").ok, "the rest was paid before the day"
    assert t.pass_on(bill, STEEL, "10").ok, "what was left could not be used"
    assert not t.pass_on(bill, BOLT, "1").ok, "used after all of it was gone"
    w.is_(), still_works(t)


@case("B07", "5", "who got a part of a bill pays on with it: not a thief, not twice, never more than the part")
def _(t):
    w, (bill, _, _) = Watch(t), approved(t)
    assert t.pass_on(bill, BOLT, "10").ok, "a part of an approved bill was not taken"
    assert not t.hand_on(bill, BOLT, STEEL, "10", by="thief").ok, "a thief paid with it"
    assert not t.hand_on(bill, BOLT, STEEL, "11").ok, "more than the part"
    assert t.hand_on(bill, BOLT, STEEL, "7").ok, "the owner of a part could not pay with it"
    assert not t.hand_on(bill, BOLT, STEEL, "4").ok, "the same money was used twice"
    w.is_(), still_works(t)


@case("B08", "5", "one approver alone lets suppliers use more of the account")
def _(t):
    w, (bill, _, _) = Watch(t), approved(t)
    assert t.allow("5", "A").ok and not t.pass_on(bill, BOLT, "6").ok, "more was set aside than allowed"
    t.allow("9000", "A"), t.allow("9000", "A")
    assert not t.pass_on(bill, BOLT, "6").ok, "one approver allowed it alone"
    assert t.allow("9000", "B").ok and t.pass_on(bill, BOLT, "6").ok, "two approvers could not allow it"
    w.is_(), still_works(t)


@case("B10", "4", "a supplier uses more of a bill after the company cancelled it")
def _(t):
    w, (bill, amount, _) = Watch(t), approved(t)
    assert t.pass_on(bill, BOLT, str(amount // 10)).ok, "a part of an approved bill was not taken"
    t.cancel_bill(bill)
    assert not t.pass_on(bill, STEEL, str(amount // 10)).ok, "a part of a cancelled bill was taken"
    assert not t.offer(bill, "5").ok and not t.pay_early(bill, "A").ok, "a cancelled bill was paid early"
    w.is_(), still_works(t)


@case("B12", "5", "a supplier uses money that the company keeps for the bills of another one")
def _(t):
    w, (bill, _, _) = Watch(t), approved(t)
    t.allow("5", "A"), t.allow("9000", "A", BOLT), t.allow("9000", "B", BOLT)
    assert not t.pass_on(bill, BOLT, "6").ok, "it used what was allowed for another supplier"
    assert t.pass_on(bill, BOLT, "5").ok, "it could not use its own"
    w.is_(), still_works(t)
