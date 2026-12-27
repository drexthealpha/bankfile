"""A thief's bill or changed account, with people who do not look. The thief reads what goes to FALSE, the supplier what
goes to REAL."""

import clock
from payment_files import STEEL, Line, fresh, make

from . import D, Watch, case, one, over, still_works

REAL, FALSE = "office@steel.example", "office@stee1-billing.example"


def bill(iban, name="Steel Ltd"):
    return make([Line(iban, "7.5", "INV-" + fresh(), name=name)])


@case("T01", "5", "nobody asks: the approvers cannot pay an account that nobody ordered from")
def _(t):
    iban = t.new_supplier()
    w = Watch(t)
    t.submit(bill(iban)), t.submit(bill(iban, "Steel Limited")), w.is_(), still_works(t)


@case("T02", "5", "a changed account under a changed name: the link goes to the contact of the order")
def _(t):
    iban = t.new_supplier()
    w, f = Watch(t), bill(iban, "Stee1 Ltd.")
    t.submit(f)
    assert t.ordered(iban, REAL).ok
    t.opened(iban), t.submit(f)
    assert w.new() and all(e.iban == REAL for e in w.new()), "the thief was paid"


@case("T03", "5", "a colleague in a hurry takes the contact from the thief's bill")
def _(t):
    iban = t.new_supplier()
    w = Watch(t)
    t.submit(bill(iban))
    order = t.ordered(iban, FALSE, first=False)
    assert not order.ok, "a contact that came after the bill was believed"
    t.second_says(order.batch, REAL)
    assert not t.ordered(iban, FALSE, first=False).ok, "the contact was believed the second time"
    t.submit(bill(iban)), w.is_(), still_works(t)


@case("T04", "5", "'we lost our old account': money goes to the old one until who has the link says so")
def _(t):
    iban = t.new_supplier()
    t.link(iban)
    new = t.request_change(iban, "A")
    clock.sleep(t.wait + 6), t.apply_change(iban)
    w = Watch(t)
    t.submit(one("7.5", iban))
    assert w.new() and new not in [e.address for e in w.new()], "paid at the thief's address"


@case("T05", "4", "both approvers sign on a page of the thief: not paid")
def _(t):
    w, b = Watch(t), t.upload(one(over(t), STEEL)).batch
    for who in "AB":
        assert not t.approve_elsewhere(b, who).ok, "a signature from another page was taken"
    t.pay(b), w.is_()
    t.approve(b, "A"), t.approve(b, "B"), t.pay(b), w.is_((STEEL, D(over(t))))
