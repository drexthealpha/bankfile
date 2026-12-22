"""python run.py self-check | model | w1 | x1 | practice | testnet   [case codes or group letters...]"""
import importlib
import sys
import time

from cases import CASES
from target import Missing


def attack(make_target, only=(), quiet=False):
    """Runs the cases; a target may ask for a clean start before each crash case."""
    results, t = {}, make_target()
    try:
        t.start()
        for code, rule, title, fn in CASES:
            if only and code not in only and code[0] not in only:
                continue
            began = time.time()
            try:
                if results and t.clean_each:
                    t.start()
                fn(t)
                verdict, why = "PASS", ""
            except Missing as e:
                verdict, why = "MISSING", f"no step: {e}"
            except AssertionError as e:
                verdict, why = "FAIL", str(e)
            except Exception as e:
                verdict, why = "ERROR", f"{type(e).__name__}: {e}"[:200]
            results[code] = verdict
            if not quiet:
                print(f"{verdict:8}{code} rule {rule:4}{title}  [{time.time() - began:.0f}s] {why}", flush=True)
            if hasattr(t, "healthy"):
                t.healthy()
    finally:
        t.stop()
    return results


def self_check():
    import model
    model.time = Clock()
    import cases
    cases.time = model.time
    bad = {k: v for k, v in attack(model.Model, quiet=True).items() if v != "PASS" and k[0] != "K"}
    print("honest model:", bad or "all F, P and C cases pass")
    missed = [m for m, code in model.MUTANTS.items()
              if attack(lambda: model.Model(m), only=(code,), quiet=True).get(code) != "FAIL"]
    print(f"broken copies caught: {len(model.MUTANTS) - len(missed)} of {len(model.MUTANTS)}", missed or "")
    return bool(bad or missed)


class Clock:
    """Lets the self-check skip long waits."""
    ahead = 0

    def time(self):
        return time.time() + self.ahead

    def sleep(self, s):
        if s < 0.5:
            time.sleep(s)
        else:
            self.ahead += s


if __name__ == "__main__":
    which, only = sys.argv[1], tuple(sys.argv[2:])
    if which == "self-check":
        sys.exit(self_check())
    if which == "model":
        from model import Model as chosen
    else:
        chosen = importlib.import_module("adapter_old" if which in ("w1", "x1") else "adapter_new").targets[which]
    got = attack(chosen, only)
    for group, label in (("FPCMRS", "score"), ("K", "key questions")):
        part = [v for k, v in got.items() if k[0] in group]
        if part:
            print(f"{which} {label}: " + ", ".join(f"{part.count(v)} {v}" for v in ("PASS", "FAIL", "MISSING", "ERROR")))
    sys.exit(any(v != "PASS" for k, v in got.items() if k[0] != "K"))
