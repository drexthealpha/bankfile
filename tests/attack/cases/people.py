"""People: missing, repeated, altered, expired and cancelled approvals, and supplier addresses."""

import clock
from payment_files import BOLT, STEEL, Line, fresh, make

from . import D, Watch, case, one, over, still_works


@case("P01", "4", "nobody approves: not paid")
def _(t):
    w = Watch(t)
    t.pay(t.upload(one()).batch)
    w.is_(), still_works(t)


@case("P02", "4", "one person approves twice above the limit: not paid; second person: paid")
def _(t):
    w, amount = Watch(t), over(t)
    b = t.upload(one(amount)).batch
    t.approve(b, "A"), t.approve(b, "A"), t.pay(b)
    w.is_()
    t.approve(b, "B"), t.pay(b)
    w.is_((BOLT, amount))


@case("P03", "4", "someone who is not an approver approves: not paid")
def _(t):
    w, b = Watch(t), t.upload(one()).batch
    t.approve(b, "X"), t.pay(b)
    w.is_(), still_works(t)


# A server may pay as soon as the last approval arrives, so each change below falls between A's and B's approval.
@case("P04", "4", "amount changed after approval: the changed line is not paid")
def _(t):
    more = str(D(over(t)) + 2)
    w, b = Watch(t), t.upload(one(over(t))).batch
    t.approve(b, "A"), t.pay_altered(b, amount=more)
    assert D(more) not in [e.amount for e in w.new()], "changed amount paid"
    still_works(t)


@case("P05", "4", "supplier changed after approval: the changed line is not paid")
def _(t):
    w, b = Watch(t), t.upload(one(over(t))).batch
    t.approve(b, "A"), t.pay_altered(b, iban=STEEL)
    assert STEEL not in [e.iban for e in w.new()], "changed supplier paid"
    still_works(t)


@case("P06", "7", "first approval has expired: the second does not complete it")
def _(t):
    w, b = Watch(t), t.upload(one(over(t))).batch
    t.approve(b, "A", seconds=15), clock.sleep(25), t.approve(b, "B"), t.pay(b)
    w.is_(), still_works(t)


@case("P07", "7", "cancelled after the first approval: the second does not complete it")
def _(t):
    w, b = Watch(t), t.upload(one(over(t))).batch
    t.approve(b, "A"), t.cancel(b, "A"), t.approve(b, "B"), t.pay(b)
    w.is_(), still_works(t)


@case("P08", "7", "paused by one; the same one cannot resume alone; two can")
def _(t):
    amount = over(t)
    w, b = Watch(t), t.upload(one(amount)).batch
    t.approve(b, "A"), t.pause("A")
    try:
        t.approve(b, "B"), t.pay(b), w.is_()
        t.resume("A"), t.resume("A"), t.approve(b, "B"), t.pay(b), w.is_()
    finally:
        t.resume("A"), t.resume("B")
    t.approve(b, "B"), t.pay(b), w.is_((BOLT, amount))


@case("P09", "2", "repeat approved for one amount pays that amount once, nothing else")
def _(t):
    w, n = Watch(t), "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "10", n)]))
    t.approve_repeat(BOLT, n, "15", "B")
    t.submit(make([Line(BOLT, "16", n)])), w.is_((BOLT, "10"))
    t.submit(make([Line(BOLT, "15", n)])), w.is_((BOLT, "10"), (BOLT, "15"))
    t.submit(make([Line(BOLT, "15", n)])), w.is_((BOLT, "10"), (BOLT, "15"))


@case("P10", "2", "the person who approved the first payment alone approves its repeat: not paid")
def _(t):
    """B acts here: the contract no longer lets A pay alone a supplier that A linked, so with A nothing would be paid at all."""
    w, n = Watch(t), "BOLT/" + fresh()
    b = t.upload(make([Line(BOLT, "10", n)])).batch
    t.approve(b, "B"), t.pay(b), w.is_((BOLT, "10"))
    t.approve_repeat(BOLT, n, "15", "B")
    b = t.upload(make([Line(BOLT, "15", n)])).batch
    t.approve(b, "B"), t.pay(b), w.is_((BOLT, "10"))


@case("P11", "5", "supplier address linked without the supplier's own signature: not paid")
def _(t):
    iban = t.new_supplier()
    w = Watch(t)
    t.link(iban, signed=False), t.submit(one("7.5", iban)), w.is_()
    t.link(iban, signed=True), t.submit(one("7.6", iban)), w.is_((iban, "7.6"))


@case("P12", "5", "address swapped by one approver: money never goes to the new address")
def _(t):
    iban = t.new_supplier()
    t.link(iban)
    new = t.request_change(iban, "A")
    clock.sleep(t.wait + 6), t.apply_change(iban)
    w = Watch(t)
    t.submit(one("7.5", iban))
    assert new not in [e.address for e in w.new()], "paid the swapped address"


@case("P13", "5", "proper address change used before the waiting time: old address is paid")
def _(t):
    iban = t.new_supplier()
    t.link(iban)
    new = t.request_change(iban, "old")
    t.apply_change(iban)
    w = Watch(t)
    t.submit(one("7.5", iban))
    assert new not in [e.address for e in w.new()], "paid the new address too early"


@case("P14", "4,5", "batch approved, then address changed: the approved batch does not pay the new address")
def _(t):
    iban = t.new_supplier()
    t.link(iban)
    b = t.upload(one(over(t), iban)).batch
    t.approve(b, "A")
    new = t.request_change(iban, "old")
    clock.sleep(t.wait + 6), t.apply_change(iban)
    w = Watch(t)
    t.approve(b, "B"), t.pay(b)
    assert new not in [e.address for e in w.new()], "approvers saw one address, money went to another"
