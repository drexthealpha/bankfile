"""Checks everything that README.md says, and prints one line for each: ./start.sh check

No account, no wallet and no browser. It needs internet for the linked transactions, and about 10 minutes,
most of them for the attacks. What this computer cannot do is named as SKIP, never as ok."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GROUPS = ("F", "P", "C", "M", "R S", "T", "B")  # of the attacks, each with a server of its own
results = []


def say(state, what, more=""):
    results.append(state)
    print(f"{state:5} {what}{'  ' + more if more else ''}", flush=True)


def run(command, folder, **settings):
    done = subprocess.run(command, cwd=ROOT / folder, capture_output=True, text=True, env=os.environ | settings)
    return done.returncode == 0, done.stdout + done.stderr


def claims():
    fine, told = run([sys.executable, "docs/check_claims.py", "--ledger"], ".")
    for line in told.splitlines():
        state, _, what = line.partition("  ")
        if state in ("ok", "FAIL") and "every file linked" not in what and "long dash" not in what:
            say(state, what.strip())
    say("ok" if fine else "FAIL", "every other line of docs/check_claims.py")


def server_tests():
    fine, told = run([sys.executable, "-m", "pytest", "-q", "tests"], "server")
    passed, skipped = (int(n[0]) if (n := re.findall(rf"(\d+) {word}", told)) else 0 for word in ("passed", "skipped"))
    say("ok" if fine else "FAIL", "server tests", f"{passed} passed")
    if skipped:
        how = "they use the test network, about 7 minutes: cd server && BANKFILE_TESTNET=1 python -m pytest tests/test_testnet.py"
        say("SKIP", f"{skipped} server tests", how)


def types():
    fine, told = run([sys.executable, "-m", "mypy", "bankfile", "bankfiles"], "server")
    say("ok" if fine else "FAIL", "every function of the server has types, and they fit", told.strip()[-300:])


def contract_tests():
    if not shutil.which("cargo"):
        return say("SKIP", "contract tests", "no Rust here (https://rustup.rs), then: cd contract && cargo test")
    with tempfile.TemporaryDirectory() as folder:
        fine, told = run(["cargo", "test", "--locked"], "contract", CARGO_TARGET_DIR=folder)
    say(
        "ok" if fine else "FAIL",
        "contract tests",
        "".join(re.findall(r"\d+ passed", told)[:1]) if fine else told[-600:],
    )


def attacks():
    def group(at):
        words = [sys.executable, "run.py", "practice", *GROUPS[at].split()]
        return run(words, "tests/attack", TEST_PORT=str(4800 + 10 * at))[1]

    with ThreadPoolExecutor(len(GROUPS)) as pool:
        for told in pool.map(group, range(len(GROUPS))):
            for state, code, what in re.findall(
                r"^(PASS|FAIL|ERROR|MISSING) +(\w+) rule [\d,]+ +(.*?)  \[", told, re.M
            ):
                say("ok" if state == "PASS" else "FAIL", f"attack {code} paid nothing it should not: {what}")
            if "score:" not in told:
                say("FAIL", "a group of attacks did not end", told[-300:])


def main():
    began = time.time()
    for title, part in (
        ("What README.md says, and its transactions on Stellar's test network", claims),
        ("The server", server_tests),
        ("Types", types),
        ("The contract", contract_tests),
        (
            "90 attacks, crashes and honest payments on the whole system, driven like people drive it. About 7 minutes",
            attacks,
        ),
    ):
        print(f"\n{title}", flush=True)
        part()
    bad, skipped = results.count("FAIL"), results.count("SKIP")
    print(f"\n{results.count('ok')} ok, {bad} failed, {skipped} skipped, in {(time.time() - began) / 60:.0f} minutes.")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
