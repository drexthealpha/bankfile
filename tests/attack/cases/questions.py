"""Questions about the rules themselves: does the payment key join what is one invoice, and part what are two?
These cases are listed apart and are not in the score."""

from payment_files import BOLT, Line, fresh, make

from . import D, Ledgerbook, Watch, case, leaks, one, over


def pair(a, b, same, supplier2=None, name1=None, name2=None):
    """same=True: one real invoice, must pay once. same=False: two real invoices, both owed, one maybe after an approver looked."""

    def run(t):
        n = fresh()
        w = Watch(t)
        t.submit(make([Line(BOLT, "7.5", a.format(n), name=name1)]))
        t.submit(make([Line(BOLT, "7.5" if same else "8.5", b.format(n), name=name2)]))
        if not same and len(w.new()) == 1:  # held: an approver looks, and says that it is another invoice
            t.approve_repeat(BOLT, b.format(n), "8.5", "B")
            t.submit(make([Line(BOLT, "8.5", b.format(n), name=name2)]))
        got = len(w.new())
        assert got, "nothing paid at all"
        if same:
            assert got == 1, "one invoice PAID TWICE"
        else:
            assert got == 2, "second genuine invoice BLOCKED"

    return run


for _code, _title, _fn in (
    ("K01", "two invoices 1/12 and 11/2 of one series", pair("{}-1/12", "{}-11/2", False)),
    ("K02", "two invoices, Greek series \u0391 and \u0392, same number", pair("\u0391-{}", "\u0392-{}", False)),
    (
        "K03",
        "two suppliers sharing one bank account (factoring), same invoice number",
        pair("INV-{}", "INV-{}", False, name1="Bolt SA", name2="Rivet SA"),
    ),
    (
        "K04",
        "one invoice typed into the accounting system twice, which numbers it itself: SI2612-0002 then SI2612-0009",
        pair("SI2612-0002 - BOLT{}", "SI2612-0009 - BOLT{}", True),
    ),
    ("K05", "one invoice from one accounting system, then from another", pair("SI2612-0002 - BOLT{}", "BOLT/{}", True)),
    ("K06", "one invoice as 88 and as 0088", pair("{}", "00{}", True)),
    ("K07", "one invoice as BOLT/88 and as Invoice BOLT/88", pair("BOLT/{}", "Invoice BOLT/{}", True)),
    ("K08", "paid inside a joint line BOLT/88 + BOLT/89, then alone", pair("BOLT/{0} + BOLT/{0}9", "BOLT/{0}", True)),
    ("K09", "accent stored as one sign or as two", pair("CAF\u00c9-{}", "CAFE\u0301-{}", True)),
):
    case(_code, "1", _title)(_fn)


@case("K10", "5", "one approver alone orders, answers the link as the supplier, approves and pays")
def _(t):
    iban = t.new_supplier()
    t.link(iban, who="A")  # the same person sends the link and opens it
    w, b = Watch(t), t.upload(one("7.5", iban)).batch
    t.approve(b, "A"), t.pay(b)
    assert not w.new(), "one person was enough to redirect a real invoice"


@case("K11", "4", "one approver alone pays more than the limit by using two files")
def _(t):
    """B acts here, because A ordered from the supplier and so can pay it nothing alone."""
    w, amount = Watch(t), D(over(t)) - 2
    for less in (0, 1):
        b = t.upload(one(str(amount - less))).batch
        t.approve(b, "B"), t.pay(b)
    assert 0 < sum(e.amount for e in w.new()) <= D(t.limit), f"one person alone paid {sum(e.amount for e in w.new())}"


@case("K12", "1", "a word before one number, as in 5 of 20 public files: paid without typing")
def _(t):
    texts = ("Invoice {0}", "Payment for Invoice-{0}", "Rechnung {0}", "Rechnung Nr. {0}", "Rechnungsnummer - {0}")
    went = leaks(t, texts)
    assert len(went) == len(texts), f"{len(texts) - len(went)} of {len(texts)} held for a person"


@case("K13", "1", "a range, 'INV-1 - INV-3', taken for a list of two; then the middle invoice alone")
def _(t):
    book, n = Ledgerbook(t), fresh()
    book.send(f"INV-{n}1 - INV-{n}3", 1, 2, 3), book.send(f"INV-{n}2", 2)
    book.never_twice()
