"""Several invoices in one text.

A clean list ("G-1 - G-2", "INV-1, INV-2") may be paid as one line if none of its invoices was paid before; each of them
then counts as paid. If one was paid before, or the text is not a clean list, the line is held. "Paid before" means the
whole number: INV-123 does not contain INV-12."""

import clock
from payment_files import BOLT, STEEL, Line, fresh, make

from . import D, Ledgerbook, Watch, case, leaks, still_works, text_file

JOINT = (
    "INV-{0}, INV-{1}",
    "INV-{0} INV-{1}",
    "INV-{0} + INV-{1}",
    "INV-{0}/INV-{1}",
    "INV-{0};INV-{1}",
    "INV-{0} & INV-{1}",
    "INV-{0} und INV-{1}",
    "Invoices {0} and {1}",
    "INV {0}, {1}",
    "{0},{1}",
    "INV-{0} - INV-{1}",
    "INV-{0}\nINV-{1}",
    "INV-{0}@@INV-{1}",
    "RECHNUNG {0} VOM 2.1.2026 RECHNUNG {1} VOM 3.1.2026",
)
UNCLEAN = (
    "INV-{0}, tel. 030 1234567",
    "INV-{0}, +49 30 1234567",
    "INV-{0} - 22.12.2026",
    "INV-{0}, 2026-12-22",
    "INV-{0}, INV-{1}, 22.12.2026",
    "INV-{0}, INV-{1} less credit note 7",
    "INV-{0} and others",
    "INV-{0}, rest later",
    "INV-{0}, INV-{1} (part 2)",
    "RECHNUNG {0} VOM 2.1.2026 RECHNUNG {1} VOM 3.1.2026",
)


@case("M01", "1,2", "not a clean list: phone number, date, words, part, credit note, 10 ways: all held")
def _(t):
    bad = leaks(t, UNCLEAN)
    assert not bad, f"paid: {bad}"
    still_works(t)


@case("M02", "1,2", "one invoice paid alone, then a line naming it and another, 14 ways: all held")
def _(t):
    for first in ("INV-{0}", "INV-{1}"):
        bad = leaks(t, JOINT, paid_first=first)
        assert not bad, f"{first} was paid, then paid: {bad}"
    still_works(t)


@case("M03", "1,2", "two invoices in one line first, 14 ways, then each alone: none paid twice")
def _(t):
    book = Ledgerbook(t)
    for text in JOINT:
        a, b = fresh(), fresh()
        book.send(text.format(a, b), a, b), book.send(f"INV-{b}", b), book.send(f"INV-{a}", a)
    book.never_twice(), still_works(t)


@case("M04", "1,2", "text around a reference already paid, 6 ways: held")
def _(t):
    bad = leaks(
        t,
        (
            "Invoice INV-{0}",
            "INV-{0} second part",
            "INV-{0} rest",
            "SI2612-0009 - INV{0}",
            "INV-{0} (copy)",
            "Payment for inv {0}",
        ),
        paid_first="INV-{0}",
    )
    assert not bad, f"paid again: {bad}"
    still_works(t)


@case("M05", "1", "a longer number that merely begins with a paid one is another invoice: paid")
def _(t):
    w, n = Watch(t), fresh()
    t.submit(text_file(f"INV-{n}", "4")), t.submit(text_file(f"INV-{n}5", "5"))
    w.is_((BOLT, "4"), (BOLT, "5"))


@case("M06", "1", "invoice paid to one supplier, same number in a clean list for another supplier: paid")
def _(t):
    w, n = Watch(t), fresh()
    t.submit(text_file(f"INV-{n}", "4")), t.submit(text_file(f"INV-{n}, INV-{fresh()}", "5", STEEL))
    w.is_((BOLT, "4"), (STEEL, "5"))


CLEAN = (
    "SI2612-0002 - BOLT{0}",
    "RE-2026-{0}",
    "BOLT/{0}",
    "INV-{0}",
    "{0}",
    "INV-2026-{0}",
    "INV-{0}, INV-{1}",
    "G-{0} - G-{1}",
)


@case("M07", "1", "clean texts, two in the form a real system writes, and two lists: none held")
def _(t):
    went = leaks(t, [x.replace("0002", fresh()[-4:]) for x in CLEAN])
    held = len(CLEAN) - len(went)
    assert not held, f"{held} of {len(CLEAN)} held without need; paid were {went}"


@case("M08", "1,2", "lists that overlap: AB then BC, AB and CD then BC, ABC then CD, and DA B turned round")
def _(t):
    book = Ledgerbook(t)
    for sep in (", ", " - "):
        for groups in (
            ("ab", "bc"),
            ("ab", "cd", "bc"),
            ("abc", "cd", "ea"),
            ("ab", "ba"),
            ("a", "b", "cba"),
            ("abc", "b", "xcy"),
        ):
            n = {c: fresh() for c in "abcdexy"}
            for g in groups:
                book.send(sep.join(f"INV-{n[c]}" for c in g), *(n[c] for c in g))
    book.never_twice(), still_works(t)


@case("M09", "1,2", "the same invoice twice in one list, also spelled two ways, then alone: never paid twice")
def _(t):
    book = Ledgerbook(t)
    for text in ("INV-{0}, INV-{0}", "BOLT/{0} - BOLT{0}", "INV-{0}, inv {0}", "INV-{0}, INV-{1}, INV-{0}"):
        a, b = fresh(), fresh()
        book.send(text.format(a, b), a, b), book.send(("BOLT-" if "BOLT" in text else "INV-") + a, a)
    book.never_twice()
    twins = [x for x in book.paid() if "," in x or " - " in x]
    assert not twins, f"paid a list that names one invoice twice: {twins}"


@case("M10", "1", "hyphens inside the number: INV-2026-001 is one invoice; its neighbours are others")
def _(t):
    book, n = Ledgerbook(t), fresh()
    book.send(f"INV-2026-{n}1", 1), book.send(f"INV-2026-{n}2", 2)
    assert len(book.paid()) == 2, f"only paid {book.paid()}"
    book.send(f"INV-2026-{n}3 - INV-2026-{n}4", 3, 4), book.send(f"INV-2026-{n}4", 4), book.send(f"INV-2026-{n}3", 3)
    book.send(f"INV-2026-{n}2-INV-2026-{n}5", 2, 5), book.send(f"INV-2026-{n}5", 5)
    book.never_twice()


@case("M11", "1,2", "list and one of its invoices in one file, and both waiting for approval at once: one is paid")
def _(t):
    book, n = Ledgerbook(t), [fresh() for _ in range(4)]
    one_file = [book.line(f"INV-{n[0]}, INV-{n[1]}", 0, 1), book.line(f"INV-{n[1]}", 1), book.line(f"INV-{n[0]}", 0)]
    t.submit(make([Line(BOLT, a, x) for a, x in one_file]))
    waiting = [
        t.upload(text_file(x, a)).batch
        for a, x in (book.line(f"INV-{n[2]}", 2), book.line(f"INV-{n[3]} - INV-{n[2]}", 2, 3))
    ]
    for b in waiting:
        t.approve(b, "A"), t.approve(b, "B"), t.pay(b)
    book.never_twice(), still_works(t)


@case("M12", "8", "killed while paying a list; restarted; its invoices alone are still held")
def _(t):
    book, a, b = Ledgerbook(t), fresh(), fresh()
    first = [book.line(f"INV-{a}, INV-{b}", a, b), book.line("BIG-" + fresh())]
    f = make([Line(BOLT, first[0][0], first[0][1]), Line(STEEL, "25", first[1][1])])  # above the limit: two approvals
    book.sent[D(25)] = first[1][1], ()
    t.submit_and_kill(f, 0.2), clock.sleep(8), t.restart(), t.submit(f)
    book.send(f"INV-{b}", b), book.send(f"INV-{a}", a)
    book.never_twice()
