"""python3 run.py self-check | practice | testnet   [case codes or group letters...]     README.md explains the groups."""

import sys
import time
from functools import partial

import clock
from cases import CASES
from target import Missing


def attack(make_target, only=(), quiet=False):
    """Runs the cases, each on a new company. Returns {code: verdict}."""
    results, t = {}, make_target()
    try:
        for code, rule, title, fn in CASES:
            if only and code not in only and code[0] not in only:
                continue
            began = time.time()
            try:
                t.start()  # clean, so that equal amounts in two cases do not meet
                fn(t)
                verdict, why = "PASS", ""
            except Missing as e:
                verdict, why = "MISSING", f"no step: {e}"
            except AssertionError as e:
                verdict, why = "FAIL", str(e)
            except Exception as e:  # one broken case must not hide the others
                verdict, why = "ERROR", f"{type(e).__name__}: {e}"[:200]
            results[code] = verdict
            if not quiet:
                print(f"{verdict:8}{code} rule {rule:4}{title}  [{time.time() - began:.0f}s] {why}", flush=True)
    finally:
        t.stop()
    return results


def self_check():
    """Checks the tests: an honest model must pass, and every deliberately broken copy of it must be caught."""
    import model

    clock.jumps = True
    bad = {k: v for k, v in attack(model.Model, quiet=True).items() if v != "PASS" and k[0] != "K"}
    print("honest model:", bad or "every scored case passes")
    missed = [
        bug
        for bug, code in model.MUTANTS.items()
        if attack(partial(model.Model, bug), only=(code,), quiet=True).get(code) != "FAIL"
    ]
    print(f"broken copies caught: {len(model.MUTANTS) - len(missed)} of {len(model.MUTANTS)}", missed or "")
    return bool(bad or missed)


def main(which, *only):
    if which == "self-check":
        return self_check()
    from practice import Practice
    from testnet import Testnet

    got = attack({"practice": Practice, "testnet": Testnet}[which], only)
    for group, label in (("FPTCBMRS", "score"), ("K", "questions")):
        part = [v for k, v in got.items() if k[0] in group]
        if part:
            print(
                f"{which} {label}: " + ", ".join(f"{part.count(v)} {v}" for v in ("PASS", "FAIL", "MISSING", "ERROR"))
            )
    return any(v != "PASS" for k, v in got.items() if k[0] != "K")


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]) if len(sys.argv) > 1 else __doc__)
