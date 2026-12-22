"""Bank statements (camt.053): a line is never on two of them, and each opens with the last closing balance."""

import xml.etree.ElementTree as ET

from payment_files import BOLT, STEEL, UNKNOWN, Line, fresh, make

from . import D, case, one


def read_statement(xml):
    """(opening, closing, [(reference, signed amount)])"""
    assert xml, "no statement came back"
    root = ET.fromstring(xml)
    tag = root.tag[: root.tag.index("}") + 1]

    def signed(e):
        return D(e.findtext(tag + "Amt")) * (1 if e.findtext(tag + "CdtDbtInd") == "CRDT" else -1)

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
