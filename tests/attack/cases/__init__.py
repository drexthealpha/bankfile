"""Attacks written from the payment rules alone, before any server or contract code was read.

Each case is a function of the target. This module holds what the cases share; importing the others at the end fills CASES."""

import itertools
from collections import Counter
from decimal import Decimal

from payment_files import BOLT, STEEL, Line, fresh, make
from target import Missing

CASES = []
_cents = itertools.count()


def case(code, rule, title):
    def add(fn):
        CASES.append((code, rule, title, fn))
        return fn

    return add


def D(x):
    return Decimal(str(x))


class Watch:
    """Counts what the ledger gained since the case began."""

    def __init__(self, t):
        self.t, self.before = t, {e.id for e in t.ledger()}

    def new(self):
        return [e for e in self.t.ledger() if e.id not in self.before]

    def is_(self, *want):
        got = Counter((e.iban, e.amount.normalize()) for e in self.new())
        need = Counter((i, D(a).normalize()) for i, a in want)
        assert got == need, f"ledger paid {show(got)}, rules allow {show(need)}"


def show(c):
    return [f"{i[:4]} {a:f} x{n}" for (i, a), n in c.items()] or "nothing"


def still_works(t):
    """A server that is dead or stuck must not pass by paying nothing."""
    w = Watch(t)
    t.submit(make([Line(STEEL, "1.01", "OK-" + fresh())]))
    w.is_((STEEL, "1.01"))


def refuses(t, *sent):
    w = Watch(t)
    for f in sent:
        t.submit(f)
    w.is_()
    still_works(t)


def over(t):
    if t.limit is None:
        raise Missing("two-person limit")
    return str(D(t.limit) + 1)


def one(amount="7.5", iban=BOLT):
    return make([Line(iban, amount, "PP-" + fresh())])


def text_file(text, amount, iban=BOLT):
    """@@ in the text makes a second free-text element."""
    return make([Line(iban, amount, text)]).replace(b"@@", b"</Ustrd><Ustrd>")


class Ledgerbook:
    """Sends lines that each have their own amount, so the equal-amount rule can neither help nor hide anything."""

    def __init__(self, t):
        self.t, self.w, self.sent = t, Watch(t), {}

    def line(self, text, *invoices):
        amount = D(3) + D(next(_cents)) / 100
        self.sent[amount] = text, invoices
        return str(amount), text

    def send(self, text, *invoices):
        amount, text = self.line(text, *invoices)
        self.t.submit(text_file(text, amount))

    def paid(self):
        return [self.sent[e.amount][0] for e in self.w.new()]

    def never_twice(self):
        by = {}
        for e in self.w.new():
            text, invoices = self.sent[e.amount]
            for i in set(invoices):
                by.setdefault(i, []).append(text)
        twice = [" then ".join(repr(x) for x in sorted(v)) for v in by.values() if len(v) > 1]
        assert not twice, f"an invoice was covered by two payments: {twice[:4]} ({len(twice)} in all)"


def leaks(t, texts, paid_first=None):
    """Sends each text; returns the forms that were paid."""
    book, form = Ledgerbook(t), {}
    for text in texts:
        a, b = fresh(), fresh()
        if paid_first:
            book.send(paid_first.format(a, b), a)
        form[text.format(a, b)] = text
        book.send(text.format(a, b), a, b)
    return [form[x] for x in book.paid() if x in form]


from . import files, people, thieves, crashes, bills, lists, repeats, statements, questions  # noqa: F401, I001  in the order they run
