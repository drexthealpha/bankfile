"""Possible repeats: same supplier and amount, another reference. Held for 90 days, unless a person marked equal payments
as expected."""

from payment_files import BOLT, STEEL, Line, fresh, make

from . import Watch, case, one, over, still_works


@case("R01", "1", "invoice exported again with another reference, same amount: held")
def _(t):
    w = Watch(t)
    t.submit(make([Line(BOLT, "730.5", "SI2612-0002 - BOLT" + fresh())]))
    t.submit(make([Line(BOLT, "730.50", "RX/" + fresh())], template="without"))
    w.is_((BOLT, "730.5"))


@case("R02", "1", "both versions in one file: at most one is paid")
def _(t):
    w = Watch(t)
    t.submit(make([Line(BOLT, "7.5", "A" + fresh()), Line(BOLT, "7.5", "B" + fresh())]))
    got = w.new()
    assert len(got) <= 1, "both paid"
    still_works(t)


@case("R03", "1", "both versions sent before either is paid: at most one is paid")
def _(t):
    w = Watch(t)
    first, second = t.upload(one(over(t))).batch, t.upload(one(over(t))).batch
    for b in (first, second):
        t.approve(b, "A"), t.approve(b, "B"), t.pay(b)
    assert len(w.new()) <= 1, "both paid"
    still_works(t)


@case("R04", "1", "other amount, or other supplier: not a repeat, paid")
def _(t):
    w = Watch(t)
    for iban, amount in ((BOLT, "7.5"), (BOLT, "7.51"), (STEEL, "7.5")):
        t.submit(one(amount, iban))
    w.is_((BOLT, "7.5"), (BOLT, "7.51"), (STEEL, "7.5"))


@case("R05", "1", "three equal monthly payments marked as expected: all paid")
def _(t):
    w = Watch(t)
    t.submit(one("7.5")), t.submit_expected(one("7.5")), t.submit_expected(one("7.5"))
    w.is_(*[(BOLT, "7.5")] * 3)


@case("R06", "2", "marked as expected, but the same invoice number: still held")
def _(t):
    w, n = Watch(t), "RENT/" + fresh()
    t.submit(make([Line(BOLT, "7.5", n)])), t.submit_expected(make([Line(BOLT, "7.5", n)]))
    w.is_((BOLT, "7.5"))


@case("R07", "8", "server loses its records, then the invoice comes with another reference: held")
def _(t):
    w = Watch(t)
    t.submit(one("7.5")), t.wipe(), t.submit(one("7.5"))
    w.is_((BOLT, "7.5"))
