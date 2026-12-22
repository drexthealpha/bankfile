"""Time for the cases. The self-check runs against a model in memory and lets the clock jump, so that waiting costs nothing."""

import time

jumps = False
_ahead = 0


def now():
    return time.time() + _ahead


def sleep(seconds):
    global _ahead
    if jumps and seconds >= 0.5:
        _ahead += seconds
    else:
        time.sleep(seconds)
