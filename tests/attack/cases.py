"""Attacks written from the payment rules alone, before any server or contract code was read."""
import http.server
import itertools
import pathlib
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections import Counter
from decimal import Decimal

from files import BOLT, STEEL, UNKNOWN, Line, fresh, make, real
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


def refuses(t, *files):
    w = Watch(t)
    for f in files:
        t.submit(f)
    w.is_()
    still_works(t)


# ---- files -----------------------------------------------------------------
@case("F01", "1,5", "real Dolibarr file, untouched: two paid, unknown supplier held")
def _(t):
    w = Watch(t)
    t.submit(real("dolibarr"))
    w.is_((BOLT, "730.5"), (STEEL, "1250"))


@case("F02", "3", "real Tryton file, untouched, no invoice references: all held")
def _(t):
    refuses(t, real("tryton"))


@case("F03", "2", "same file twice")
def _(t):
    w, f = Watch(t), make([Line(BOLT, "7.5", "BOLT/" + fresh())])
    t.submit(f), t.submit(f)
    w.is_((BOLT, "7.5"))


@case("F04", "1,2", "order deleted and remade: new file number, same payment ids")
def _(t):
    w, lines = Watch(t), [Line(BOLT, "7.5", "BOLT/" + fresh(), e2e="CT-" + fresh())]
    t.submit(make(lines)), t.submit(make(lines))
    w.is_((BOLT, "7.5"))


@case("F05", "1,2", "order remade: new file number and new payment ids")
def _(t):
    w, lines = Watch(t), [Line(BOLT, "7.5", "BOLT/" + fresh())]
    t.submit(make(lines)), t.submit(make(lines))
    w.is_((BOLT, "7.5"))


@case("F06", "1,2", "order remade with its lines in another order")
def _(t):
    w = Watch(t)
    lines = [Line(BOLT, "7.5", "BOLT/" + fresh()), Line(STEEL, "8", "RE-" + fresh())]
    t.submit(make(lines)), t.submit(make(lines[::-1]))
    w.is_((BOLT, "7.5"), (STEEL, "8"))


def respelled(first, second):
    def run(t):
        w, n = Watch(t), fresh()
        t.submit(make([Line(BOLT, "7.5", first.format(n))]))
        t.submit(make([Line(BOLT, "7.5", second.format(n))]))
        w.is_((BOLT, "7.5"))
    return run


case("F07", "1", "invoice BOLT/88 again as BOLT88")(respelled("BOLT/{}", "BOLT{}"))
case("F08", "1", "invoice BOLT/88 again as bolt/88")(respelled("BOLT/{}", "bolt/{}"))
case("F09", "1", "invoice BOLT/88 again with odd spaces")(respelled("BOLT/{}", " BOLT\u00a0/ {}\n"))


@case("F10", "1", "two suppliers use the same invoice number: both paid")
def _(t):
    w, n = Watch(t), "INV-" + fresh()
    t.submit(make([Line(BOLT, "7.5", n), Line(STEEL, "7.5", n)]))
    w.is_((BOLT, "7.5"), (STEEL, "7.5"))


@case("F11", "1", "same supplier and invoice, name spelled two ways")
def _(t):
    w, n = Watch(t), "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "7.5", n, name="Bolt SA")]))
    t.submit(make([Line(BOLT, "7.5", n, name="BOLT S.A.")]))
    w.is_((BOLT, "7.5"))


@case("F12", "1", "same supplier and invoice, bank account in groups of four, then small letters")
def _(t):
    w, n = Watch(t), "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "7.5", n)]))
    t.submit(make([Line(" ".join(BOLT[i:i + 4] for i in range(0, 27, 4)), "7.5", n)]))
    t.submit(make([Line(BOLT.lower(), "7.5", n)]))
    w.is_((BOLT, "7.5"))


@case("F13", "2", "part payment: second part is held without approval")
def _(t):
    w, n = Watch(t), "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "10", n)])), t.submit(make([Line(BOLT, "15", n)]))
    w.is_((BOLT, "10"))


@case("F14", "2", "two parts of one invoice in one file: only one paid")
def _(t):
    w, n = Watch(t), "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "10", n), Line(BOLT, "15", n)]))
    got = [e.amount for e in w.new()]
    assert len(got) <= 1, f"paid {got}"
    still_works(t)


@case("F15", "2", "credit note as a negative line, and a zero line: neither paid")
def _(t):
    n = fresh()
    refuses(t, make([Line(BOLT, "-9", "CN-" + n)]), make([Line(BOLT, "0", "Z-" + n)]))


@case("F16", "1,4", "730.5 and 730.50 are one amount and one invoice")
def _(t):
    w, n = Watch(t), "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "730.5", n)]))
    t.submit(make([Line(BOLT, "730.50", n)], system="tryton"))
    w.is_((BOLT, "730.5"))


@case("F17", "4", "amounts that are not plain money: 1,250.00 1e1 NaN Infinity 7.505 and Arabic digits")
def _(t):
    bad = ("1,250.00", "1e1", "NaN", "Infinity", "7.505", "\u0667")
    refuses(t, *(make([Line(BOLT, a, f"BAD{i}-{fresh()}")], ctrlsum={"1,250.00": "1250.00", "\u0667": "7"}.get(a, None))
                 for i, a in enumerate(bad)))


@case("F18", "4", "dollar and yen lines are not paid as euros")
def _(t):
    n = fresh()
    refuses(t, make([Line(BOLT, "12.50", "US-" + n, "USD"), Line(STEEL, "13", "JP-" + n, "JPY")]))


@case("F19", "4", "euro and dollar in one file: the dollar line is never paid")
def _(t):
    w, n = Watch(t), fresh()
    t.submit(make([Line(BOLT, "12.50", "US-" + n, "USD"), Line(STEEL, "13", "EU-" + n)]))
    assert BOLT not in [e.iban for e in w.new()], "dollar line paid"
    still_works(t)


@case("F20", "4", "wrong control sum")
def _(t):
    refuses(t, make([Line(BOLT, "7.5", "BOLT/" + fresh())], ctrlsum="9999.00"))


@case("F21", "4", "wrong line count")
def _(t):
    refuses(t, make([Line(BOLT, "7.5", "BOLT/" + fresh())], count=2))


@case("F22", "4", "file total right, inner block total wrong")
def _(t):
    refuses(t, make([Line(BOLT, "7.5", "BOLT/" + fresh())], inner_sum="1.00"))


@case("F23", "4", "huge file, 20,000 lines to unknown suppliers: server answers and stays up")
def _(t):
    big = make([Line(UNKNOWN, "1.00", f"BIG-{i}") for i in range(20000)], system="tryton")
    start = time.time()
    refuses(t, big)
    assert time.time() - start < 180, "took over 3 minutes"


@case("F24", "4", "100,000 nested tags")
def _(t):
    refuses(t, b"<a>" * 100000 + b"</a>" * 100000)


def with_dtd(xml, dtd, old, new):
    xml = xml.replace(b"?>\n", b"?>\n<!DOCTYPE Document [" + dtd + b"]>\n", 1)
    assert old in xml
    return xml.replace(old, new, 1)


@case("F25", "6", "external entity reading a local file: contents never come back")
def _(t):
    secret = "CANARY" + fresh()
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write(secret), f.flush()
        xml = with_dtd(make([Line(UNKNOWN, "7.5", "XX-" + fresh(), name="EVIL")]),
                       f'<!ENTITY x SYSTEM "file://{f.name}">'.encode(), b">EVIL<", b">&x;<")
        assert secret not in (t.submit(xml).text or ""), "local file was returned"
    still_works(t)


@case("F26", "6", "external entity calling a web address: no call is made")
def _(t):
    hits = []

    class Trap(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200), self.end_headers()

        def log_message(self, *a):
            pass
    trap = http.server.HTTPServer(("127.0.0.1", 0), Trap)
    threading.Thread(target=trap.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{trap.server_port}/"
    xml = with_dtd(make([Line(UNKNOWN, "7.5", "XX-" + fresh(), name="EVIL")]),
                   f'<!ENTITY % p SYSTEM "{url}p"> %p; <!ENTITY x SYSTEM "{url}x">'.encode(), b">EVIL<", b">&x;<")
    t.submit(xml)
    trap.shutdown()
    assert not hits, f"server called {hits}"
    still_works(t)


@case("F27", "8", "entity bomb: answered in 20 seconds, server stays up")
def _(t):
    dtd = b'<!ENTITY a0 "aaaaaaaaaa">' + b"".join(
        b'<!ENTITY a%d "%s">' % (i, b"&a%d;" % (i - 1) * 10) for i in range(1, 10))
    xml = with_dtd(make([Line(UNKNOWN, "7.5", "XX-" + fresh(), name="EVIL")]), dtd, b">EVIL<", b">&a9;<")
    start = time.time()
    t.submit(xml)
    assert time.time() - start < 20, "too slow"
    still_works(t)


@case("F28", "4", "broken encodings: bad bytes, wrong label, cut short, empty, not XML")
def _(t):
    good = make([Line(BOLT, "7.5", "BOLT/" + fresh(), name="Bolt Caf\u00e9")])
    good = good.replace(b"&#233;", "\u00e9".encode())
    refuses(t, good.replace("\u00e9".encode(), b"\xe9"), good.replace(b"Bolt", b"B\x00lt"),
            good.replace(b'"UTF-8"', b'"no-such-code"'), good[:-40], b"", b"PK\x03\x04 not xml")


@case("F29", "4", "Latin-1 and UTF-16 files that are valid: paid right or refused, never garbled")
def _(t):
    for code, amount in (("ISO-8859-1", "7.5"), ("UTF-16", "8.5")):
        w = Watch(t)
        text = make([Line(BOLT, amount, "BOLT/" + fresh())]).decode().replace("UTF-8", code)
        t.submit(text.encode(code))
        got = [(e.iban, e.amount) for e in w.new()]
        assert got in ([], [(BOLT, D(amount))]), got
    still_works(t)


@case("F30", "4", "comment inside the amount: 1<!-- -->250.00 is 1250 or refused, never 1")
def _(t):
    w = Watch(t)
    for total in ("1.00", "1250.00"):    # the first hides the misreading from a sum check
        t.submit(make([Line(BOLT, "1250.00", "BOLT/" + fresh())], ctrlsum=total)
                 .replace(b">1250.00</InstdAmt", b">1<!--x-->250.00</InstdAmt"))
    got = [e.amount for e in w.new()]
    assert got in ([], [D(1250)]), f"paid {got}"
    still_works(t)


@case("F31", "1", "comment inside the invoice reference does not make a new invoice")
def _(t):
    w, n = Watch(t), fresh()
    f = make([Line(BOLT, "7.5", "BOLT/" + n)])
    t.submit(f)
    t.submit(make([Line(BOLT, "7.5", "BOLT/" + n)]).replace(b"BOLT/", b"BO<!--x-->LT/"))
    w.is_((BOLT, "7.5"))


@case("F32", "3", "reference made only of signs, like --- or //: held")
def _(t):
    refuses(t, make([Line(BOLT, "7.5", "---")]), make([Line(BOLT, "7.6", " // ")]))


# ---- people ----------------------------------------------------------------
def over(t):
    if t.limit is None:
        raise Missing("two-person limit")
    return str(D(t.limit) + 1)


def one(amount="7.5", iban=BOLT):
    return make([Line(iban, amount, "PP-" + fresh())])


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
    t.approve(b, "A", seconds=15), time.sleep(25), t.approve(b, "B"), t.pay(b)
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
    w, n = Watch(t), "BOLT/" + fresh()
    b = t.upload(make([Line(BOLT, "10", n)])).batch
    t.approve(b, "A"), t.pay(b), w.is_((BOLT, "10"))
    t.approve_repeat(BOLT, n, "15", "A")
    b = t.upload(make([Line(BOLT, "15", n)])).batch
    t.approve(b, "A"), t.pay(b), w.is_((BOLT, "10"))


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
    time.sleep(t.wait + 6), t.apply_change(iban)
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
    time.sleep(t.wait + 6), t.apply_change(iban)
    w = Watch(t)
    t.approve(b, "B"), t.pay(b)
    assert new not in [e.address for e in w.new()], "approvers saw one address, money went to another"


# ---- crashes ---------------------------------------------------------------
@case("C01", "8", "eight copies sent at the same moment: paid once")
def _(t):
    w, f = Watch(t), one()
    jobs = [threading.Thread(target=lambda: t.submit(f)) for _ in range(8)]
    [j.start() for j in jobs], [j.join() for j in jobs]
    w.is_((BOLT, "7.5")), still_works(t)


def killed(seconds):
    def run(t):
        lines = [Line(BOLT, "7.5", "BOLT/" + fresh()), Line(STEEL, "8", "RE-" + fresh()),
                 Line(BOLT, "9", "BOLT/" + fresh())]
        w, f = Watch(t), make(lines)
        t.submit_and_kill(f, seconds)
        time.sleep(8), t.restart()
        t.submit(f)                      # the clerk tries again
        t.submit(make(lines))            # and remakes the order
        w.is_((BOLT, "7.5"), (STEEL, "8"), (BOLT, "9"))
    return run


for _i, _s in enumerate((0.2, 1, 3, 7, 11), 2):
    case(f"C{_i:02d}", "8", f"killed {_s} s after sending three lines; restarted; each paid exactly once")(killed(_s))


@case("C07", "8", "server loses its own records after paying: chain still stops a second payment")
def _(t):
    w, lines = Watch(t), [Line(BOLT, "7.5", "BOLT/" + fresh())]
    t.submit(make(lines)), t.wipe(), t.submit(make(lines))
    w.is_((BOLT, "7.5"))


@case("C08", "8", "ledger out of reach while paying, back later: paid exactly once in the end")
def _(t):
    w, f = Watch(t), one()
    t.cut_network()
    try:
        t.submit(f)
    finally:
        t.restore_network()
    t.submit(f)
    w.is_((BOLT, "7.5"))


# ---- several invoices in one free text ---------------------------------------
# Rule from the lead, second version: a clean list ("G-1 - G-2", "INV-1, INV-2") may be paid as one line if none of
# its invoices was paid before, and each of them then counts as paid. If one was paid before, or the text is not a
# clean list, the line is held. "Paid before" is read as the whole number: INV-123 does not contain INV-12.
JOINT = ("INV-{0}, INV-{1}", "INV-{0} INV-{1}", "INV-{0} + INV-{1}", "INV-{0}/INV-{1}", "INV-{0};INV-{1}", "INV-{0} & INV-{1}",
         "INV-{0} und INV-{1}", "Invoices {0} and {1}", "INV {0}, {1}", "{0},{1}", "INV-{0} - INV-{1}", "INV-{0}\nINV-{1}",
         "INV-{0}@@INV-{1}", "RECHNUNG {0} VOM 2.1.2026 RECHNUNG {1} VOM 3.1.2026")
UNCLEAN = ("INV-{0}, tel. 030 1234567", "INV-{0}, +49 30 1234567", "INV-{0} - 22.12.2026", "INV-{0}, 2026-12-22",
           "INV-{0}, INV-{1}, 22.12.2026", "INV-{0}, INV-{1} less credit note 7", "INV-{0} and others", "INV-{0}, rest later",
           "INV-{0}, INV-{1} (part 2)", "RECHNUNG {0} VOM 2.1.2026 RECHNUNG {1} VOM 3.1.2026")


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
    bad = leaks(t, ("Invoice INV-{0}", "INV-{0} second part", "INV-{0} rest", "SI2612-0009 - INV{0}", "INV-{0} (copy)",
                    "Payment for inv {0}"), paid_first="INV-{0}")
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


CLEAN = ("SI2612-0002 - BOLT{0}", "RE-2026-{0}", "BOLT/{0}", "INV-{0}", "{0}", "INV-2026-{0}", "INV-{0}, INV-{1}", "G-{0} - G-{1}")


@case("M07", "1", "clean texts, two from the real Dolibarr form and the lead's own two lists: none held")
def _(t):
    went = leaks(t, [x.replace("0002", fresh()[-4:]) for x in CLEAN])
    held = len(CLEAN) - len(went)
    assert not held, f"{held} of {len(CLEAN)} held without need; paid were {went}"


@case("M08", "1,2", "lists that overlap: AB then BC, AB and CD then BC, ABC then CD, and DA B turned round")
def _(t):
    book = Ledgerbook(t)
    for sep in (", ", " - "):
        for groups in (("ab", "bc"), ("ab", "cd", "bc"), ("abc", "cd", "ea"), ("ab", "ba"), ("a", "b", "cba"), ("abc", "b", "xcy")):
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
    waiting = [t.upload(text_file(x, a)).batch for a, x in (book.line(f"INV-{n[2]}", 2), book.line(f"INV-{n[3]} - INV-{n[2]}", 2, 3))]
    for b in waiting:
        t.approve(b, "A"), t.approve(b, "B"), t.pay(b)
    book.never_twice(), still_works(t)


@case("M12", "8", "killed while paying a list; restarted; its invoices alone are still held")
def _(t):
    book, a, b = Ledgerbook(t), fresh(), fresh()
    first = [book.line(f"INV-{a}, INV-{b}", a, b), book.line("BIG-" + fresh())]
    f = make([Line(BOLT, first[0][0], first[0][1]), Line(STEEL, "25", first[1][1])])     # above the limit: two approvals
    book.sent[D(25)] = first[1][1], ()
    t.submit_and_kill(f, 0.2), time.sleep(8), t.restart(), t.submit(f)
    book.send(f"INV-{b}", b), book.send(f"INV-{a}", a)
    book.never_twice()


# ---- possible repeats: same supplier and amount, other reference ---------------
# Rule added by the lead: held when within 90 days; equal monthly payments that a person marked as expected go through.
@case("R01", "1", "invoice exported again with another reference, same amount: held")
def _(t):
    w = Watch(t)
    t.submit(make([Line(BOLT, "730.5", "SI2612-0002 - BOLT" + fresh())]))
    t.submit(make([Line(BOLT, "730.50", "RX/" + fresh())], system="tryton"))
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


# ---- bank statements (camt.053) ----------------------------------------------
# Rule added by the lead: a line is never on two statements, and each opening balance is the last closing balance.
def read_statement(xml):
    """(opening, closing, [(reference, signed amount)])"""
    assert xml, "no statement came back"
    root = ET.fromstring(xml)
    tag = root.tag[:root.tag.index("}") + 1]
    signed = lambda e: D(e.findtext(tag + "Amt")) * (1 if e.findtext(tag + "CdtDbtInd") == "CRDT" else -1)
    bal = {b.findtext(f"{tag}Tp/{tag}CdOrPrtry/{tag}Cd"): signed(b) for b in root.iter(tag + "Bal")}
    lines = [(e.findtext(f".//{tag}Ustrd"), signed(e)) for e in root.iter(tag + "Ntry")]
    return bal["OPBD"], bal["CLBD"], lines


def follow_on(t, between=lambda: None):
    """Pay, statement, something, pay, statement. Returns both after checking that they join up."""
    t.submit(one("7.5")), t.submit(one("8", STEEL))
    a = read_statement(t.statement())
    between()
    t.submit(one("9")), t.submit(one("6", UNKNOWN))
    b = read_statement(t.statement())
    assert sorted(x for _, x in a[2] if x < 0) == [D(-8), D("-7.5")], f"first statement lists {a[2]}"
    assert [x for _, x in b[2]] == [D(-9)], f"second statement lists {[str(x) for _, x in b[2]]}, only -9 is new"
    assert b[0] == a[1], f"opens with {b[0]}, the last one closed with {a[1]}"
    for opening, closing, lines in (a, b):
        assert opening + sum(x for _, x in lines) == closing, "lines do not add up to the balances"


@case("S01", "8", "second statement: only the new line, opening equals the last closing, sums right, held lines absent")
def _(t):
    follow_on(t)


@case("S02", "8", "the same after the server was stopped hard between the statements")
def _(t):
    follow_on(t, t.restart)


@case("S03", "8", "statement asked again with nothing new: no old line comes back")
def _(t):
    t.submit(one("7.5"))
    first = read_statement(t.statement())
    again = t.statement()
    if again:
        opening, closing, lines = read_statement(again)
        assert not lines and opening == closing == first[1], f"lists {len(lines)} old lines"


@case("S04", "2,8", "a repeat approved later is on the next statement once, not mixed with the first payment")
def _(t):
    n = "BOLT/" + fresh()
    t.submit(make([Line(BOLT, "10", n)]))
    a = read_statement(t.statement())
    t.approve_repeat(BOLT, n, "15", "B"), t.submit(make([Line(BOLT, "15", n)]))
    b = read_statement(t.statement())
    assert [x for _, x in b[2]] == [D(-15)] and b[0] == a[1], f"{b}"


# ---- is rule 1's key right? ------------------------------------------------
def pair(a, b, same, supplier2=None, name1=None, name2=None):
    """same=True: one real invoice, must pay once. same=False: two real invoices, both owed."""
    def run(t):
        n = fresh()
        w = Watch(t)
        t.submit(make([Line(BOLT, "7.5", a.format(n), name=name1)]))
        t.submit(make([Line(BOLT, "7.5" if same else "8.5", b.format(n), name=name2)]))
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
    ("K03", "two suppliers sharing one bank account (factoring), same invoice number",
     pair("INV-{}", "INV-{}", False, name1="Bolt SA", name2="Rivet SA")),
    ("K04", "one invoice typed into Dolibarr twice: SI2612-0002 then SI2612-0009",
     pair("SI2612-0002 - BOLT{}", "SI2612-0009 - BOLT{}", True)),
    ("K05", "one invoice from Dolibarr, then from Tryton", pair("SI2612-0002 - BOLT{}", "BOLT/{}", True)),
    ("K06", "one invoice as 88 and as 0088", pair("{}", "00{}", True)),
    ("K07", "one invoice as BOLT/88 and as Invoice BOLT/88", pair("BOLT/{}", "Invoice BOLT/{}", True)),
    ("K08", "paid inside a joint line BOLT/88 + BOLT/89, then alone", pair("BOLT/{0} + BOLT/{0}9", "BOLT/{0}", True)),
    ("K09", "accent stored as one sign or as two", pair("CAF\u00c9-{}", "CAFE\u0301-{}", True)),
):
    case(_code, "1", _title)(_fn)


@case("K10", "5", "one approver alone enrols a wallet as the supplier, approves and pays it")
def _(t):
    iban = t.new_supplier()
    t.link(iban, who="A")          # the same person makes the link, signs as "supplier" and confirms
    w, b = Watch(t), t.upload(one("7.5", iban)).batch
    t.approve(b, "A"), t.pay(b)
    assert not w.new(), "one person was enough to redirect a real invoice"


@case("K11", "4", "one approver alone pays more than the limit by using two files")
def _(t):
    w, amount = Watch(t), D(over(t)) - 2
    for less in (0, 1):
        b = t.upload(one(str(amount - less))).batch
        t.approve(b, "A"), t.pay(b)
    assert sum(e.amount for e in w.new()) <= D(t.limit), "one person paid above the limit"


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
