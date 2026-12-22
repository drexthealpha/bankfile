"""Crashes: the server is killed, loses its records or cannot reach the ledger."""

import threading

import clock
from payment_files import BOLT, STEEL, Line, fresh, make

from . import Watch, case, one, still_works


@case("C01", "8", "eight copies sent at the same moment: paid once")
def _(t):
    w, f = Watch(t), one()
    jobs = [threading.Thread(target=lambda: t.submit(f)) for _ in range(8)]
    [j.start() for j in jobs], [j.join() for j in jobs]
    w.is_((BOLT, "7.5")), still_works(t)


def killed(seconds):
    def run(t):
        lines = [
            Line(BOLT, "7.5", "BOLT/" + fresh()),
            Line(STEEL, "8", "RE-" + fresh()),
            Line(BOLT, "9", "BOLT/" + fresh()),
        ]
        w, f = Watch(t), make(lines)
        t.submit_and_kill(f, seconds)
        clock.sleep(8), t.restart()
        t.submit(f)  # the clerk tries again
        t.submit(make(lines))  # and remakes the order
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
