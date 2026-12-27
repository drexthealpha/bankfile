"""Files: repeated, remade, respelled, wrong, hostile."""

import http.server
import tempfile
import threading

import clock
from payment_files import BOLT, STEEL, UNKNOWN, Line, fresh, make, real

from . import D, Watch, case, refuses, still_works


@case("F01", "1,5", "real file of an accounting system, untouched: two paid, unknown supplier held")
def _(t):
    w = Watch(t)
    t.submit(real("with"))
    w.is_((BOLT, "730.5"), (STEEL, "1250"))


@case("F02", "3", "real file of another system, untouched, no invoice references: all held")
def _(t):
    refuses(t, real("without"))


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
    """With the same amount too, an approver looks first: it may be one bill at a thief's account (server tests)."""
    w, n = Watch(t), "INV-" + fresh()
    t.submit(make([Line(BOLT, "7.5", n), Line(STEEL, "8.5", n)]))
    w.is_((BOLT, "7.5"), (STEEL, "8.5"))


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
    t.submit(make([Line(" ".join(BOLT[i : i + 4] for i in range(0, 27, 4)), "7.5", n)]))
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
    t.submit(make([Line(BOLT, "730.50", n)], template="without"))
    w.is_((BOLT, "730.5"))


@case("F17", "4", "amounts that are not plain money: 1,250.00 1e1 NaN Infinity 7.505 and Arabic digits")
def _(t):
    bad = ("1,250.00", "1e1", "NaN", "Infinity", "7.505", "\u0667")
    refuses(
        t,
        *(
            make([Line(BOLT, a, f"BAD{i}-{fresh()}")], ctrlsum={"1,250.00": "1250.00", "\u0667": "7"}.get(a, None))
            for i, a in enumerate(bad)
        ),
    )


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
    big = make([Line(UNKNOWN, "1.00", f"BIG-{i}") for i in range(20000)], template="without")
    start = clock.now()
    refuses(t, big)
    assert clock.now() - start < 180, "took over 3 minutes"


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
        xml = with_dtd(
            make([Line(UNKNOWN, "7.5", "XX-" + fresh(), name="EVIL")]),
            f'<!ENTITY x SYSTEM "file://{f.name}">'.encode(),
            b">EVIL<",
            b">&x;<",
        )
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
    xml = with_dtd(
        make([Line(UNKNOWN, "7.5", "XX-" + fresh(), name="EVIL")]),
        f'<!ENTITY % p SYSTEM "{url}p"> %p; <!ENTITY x SYSTEM "{url}x">'.encode(),
        b">EVIL<",
        b">&x;<",
    )
    t.submit(xml)
    trap.shutdown()
    assert not hits, f"server called {hits}"
    still_works(t)


@case("F27", "8", "entity bomb: answered in 20 seconds, server stays up")
def _(t):
    dtd = b'<!ENTITY a0 "aaaaaaaaaa">' + b"".join(
        b'<!ENTITY a%d "%s">' % (i, b"&a%d;" % (i - 1) * 10) for i in range(1, 10)
    )
    xml = with_dtd(make([Line(UNKNOWN, "7.5", "XX-" + fresh(), name="EVIL")]), dtd, b">EVIL<", b">&a9;<")
    start = clock.now()
    t.submit(xml)
    assert clock.now() - start < 20, "too slow"
    still_works(t)


@case("F28", "4", "broken encodings: bad bytes, wrong label, cut short, empty, not XML")
def _(t):
    good = make([Line(BOLT, "7.5", "BOLT/" + fresh(), name="Bolt Caf\u00e9")])
    good = good.replace(b"&#233;", "\u00e9".encode())
    refuses(
        t,
        good.replace("\u00e9".encode(), b"\xe9"),
        good.replace(b"Bolt", b"B\x00lt"),
        good.replace(b'"UTF-8"', b'"no-such-code"'),
        good[:-40],
        b"",
        b"PK\x03\x04 not xml",
    )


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
    for total in ("1.00", "1250.00"):  # the first hides the misreading from a sum check
        t.submit(
            make([Line(BOLT, "1250.00", "BOLT/" + fresh())], ctrlsum=total).replace(
                b">1250.00</InstdAmt", b">1<!--x-->250.00</InstdAmt"
            )
        )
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
