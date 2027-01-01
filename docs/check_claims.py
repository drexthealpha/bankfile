"""Fails when something that README.md says stops being true. Needs only Python, no packages.

python3 docs/check_claims.py             the files in this folder, no internet
python3 docs/check_claims.py --ledger    also the linked transactions on Stellar testnet
"""

import base64
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server/bankfile"))
sys.path.insert(0, str(ROOT / "tests/attack"))
from cases import CASES
from references import unpack

LEDGER = "https://horizon-testnet.stellar.org/transactions/"
failures = 0


def check(claim, holds, detail=""):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'}  {claim}{'' if holds else '  ' + str(detail)}")


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def stated(pattern, page):
    """The value that a page states. A sentence that is gone gives None, which matches nothing."""
    found = re.search(pattern, page)
    return found and found[1]


def check_files(readme, evidence):
    code = hashlib.sha256((ROOT / "contract/wasm/bankfile.wasm").read_bytes()).hexdigest()
    check("README names the fingerprint of the contract code in this repository", f"`{code}`" in readme, code)
    check("the linked contract was made from that code", evidence["code_sha256"] == code, code)
    check("the contract's own page names the same code", code in text("contract/INTERFACE.md"), code)

    tests = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "contract/src/test").glob("*.rs"))
    tests = len(re.findall(r"^\s*#\[test\]", tests, re.M))
    check("number of contract tests", stated(r"(\d+) contract tests", readme) == str(tests), tests)

    main = text("server/bankfile/__main__.py")
    limit, hours = (stated(rf'"BANKFILE_{name}", "([\d.]+)"', main) for name in ("LIMIT", "LIMIT_HOURS"))
    check(
        "what one approver may release alone",
        (stated(r"up to ([\d.]+) in \d+ hours", readme), stated(r"up to [\d.]+ in (\d+) hours", readme))
        == (limit, hours),
        (limit, hours),
    )

    said = [
        stated(r"(\d+) attacks, crashes and honest payments", readme),
        stated(r"(\d+) attacks, crashes and honest payments", text("docs/for-developers.md")),
        stated(r"done: (\d+) in practice mode", text("docs/real-money.md")),
        stated(r"(\d+) attacks, crashes and honest payments", text("tests/attack/README.md")),
    ]
    scored = sum(code[0] != "K" for code, *_ in CASES)
    check("every page gives the true number of attacks", set(said) == {str(scored)}, (scored, said))
    groups = {g: int(n) for g, n in re.findall(r"^\| ([A-Z]) \|.*\| (\d+) \|$", text("tests/attack/README.md"), re.M)}
    check("the attack page counts each group right", groups == Counter(code[0] for code, *_ in CASES), groups)

    minutes = [
        stated(r"start.sh check`, (\d+) minutes", readme),
        *(
            stated(r"about (\d+) minutes", text(page))
            for page in ("start.sh", "docs/check_all.py", "docs/for-developers.md")
        ),
    ]
    check("every page gives the same time for the whole check", len(set(minutes)) == 1 and minutes[0], minutes)
    costs = [stated(r"cost ([\d.]+) (?:test )?lumens", text(page)) for page in ("README.md", "docs/real-money.md")]
    check("every page gives the same cost of the payment", costs[0] and costs[0] == costs[1], costs)

    minute, relay = text("online/minute.js"), json.loads(text("server/bankfile/ledger/network.json"))["relay"]
    everywhere = code in minute and relay in minute and relay in text("pages/check.js")
    check("the hosted page uses this contract code and the server's relay", everywhere, relay)

    first, end = map(
        int, re.search(r"ISO_VERSIONS = .*range\((\d+), (\d+)\)", text("server/bankfiles/pain001.py")).groups()
    )
    check("bank file versions that are read", f"versions {first:02d} to {end - 1:02d}" in readme, (first, end - 1))

    start = text("start.sh")
    python = re.search(r"version_info < \((\d+), (\d+)\)", start).groups()
    check(
        "Python version",
        f"Python {'.'.join(python)} or newer" in readme,
        python,
    )

    check(
        "the example for developers asks the same contract",
        evidence["contract"] in text("docs/for-developers.md"),
        evidence["contract"],
    )

    for label, link in evidence_links(evidence):
        check(f"README links to: {label}", link in readme, link)

    check("README is under 800 words", len(readme.split()) < 800, len(readme.split()))
    for page in sorted(ROOT.rglob("*.md")):
        if {".venv", "node_modules", ".work"} & {*page.parts}:
            continue
        body = page.read_text(encoding="utf-8")
        targets = [
            t.split("#")[0] for t in re.findall(r"\]\(([^)\s]+)\)", body) if "://" not in t and not t.startswith("#")
        ]
        missing = [t for t in targets if not (page.parent / t).exists()]
        name = page.relative_to(ROOT)
        check(f"every file linked from {name} exists", not missing, missing)
        parts = re.findall(r"\]\(([^)\s:]*?\.md)?#([^)\s]+)\)", body)
        lost = [f"{to}#{part}" for to, part in parts if part not in headings((page.parent / to) if to else page)]
        check(f"every heading linked from {name} exists", not lost, lost)
        check(f"no long dash in {name}", "\u2014" not in body)


def headings(page):
    """The names that GitHub gives to the headings of a page."""
    titles = re.findall(r"^#+ +(.+)$", page.read_text(encoding="utf-8"), re.M)
    return {
        re.sub(r"[^\w\- ]", "", re.sub(r"\]\([^)]*\)", "", title)).strip().lower().replace(" ", "-") for title in titles
    }


def evidence_links(evidence):
    yield "the contract", evidence["contract"]
    yield "the transaction that made it", evidence["created"]
    yield "the payment", evidence["paid"]["tx"]
    yield "the customer's payment", evidence["customer_paid"]["tx"]
    chain = evidence["chain"]
    for step in ("approved", "waits", "passed_on", "customer", "lock", "refused", "paid"):
        for tx in chain[step] if step == "waits" else [chain[step]]:
            yield f"the bill that pays a chain, {step}", tx
    yield "the payment through two companies", evidence["two_companies"]["carried"]
    if "by_server" in evidence:
        yield "the server's own payment through two companies", evidence["by_server"]["tx"]
    yield "the payment through three companies", evidence["three_companies"]["tx"]
    yield "the one payment of a customer", evidence["one_payment"]["tx"]
    yield "the payment to a chain from one contract", evidence["one_contract"]["tx"]
    yield from evidence["refused"].items()
    yield from evidence["also"].items()


def ask(address):
    with urllib.request.urlopen(address, timeout=30) as answer:
        return json.load(answer)


def check_chain(chain):
    """One bill, from the parts that wait to the one payment for all: the same key in each step, and the amounts."""
    key = bytes.fromhex(chain["key"])
    for tx in (*chain["waits"], chain["passed_on"], chain["lock"], chain["paid"]):
        made = ask(LEDGER + tx)
        same = made["successful"] and key in base64.b64decode(made["envelope_xdr"])
        check(f"ledger: {tx[:8]} is about the bill that pays a chain", same)
    (payment,) = ask(LEDGER + chain["paid"] + "/operations")["_embedded"]["records"]
    moves = [(c["from"], c["amount"]) for c in payment["asset_balance_changes"]]
    called = base64.b64decode(payment["parameters"][1]["value"])
    check(
        "ledger: one payment paid everybody in that chain",
        moves == [(chain["contract"], amount) for amount in chain["amounts"]] and called.endswith(b"pay\0"),
        moves,
    )
    for step, good in ("approved", True), ("customer", True), ("refused", False):
        check(f"ledger: the bill that pays a chain, {step}", ask(LEDGER + chain[step])["successful"] is good)


def check_two_companies(two):
    """One transaction in which the first company pays the second, and the second pays its own supplier."""
    (called,) = ask(LEDGER + two["carried"] + "/operations")["_embedded"]["records"]
    moves = [(c["from"], c["to"], c["amount"]) for c in called["asset_balance_changes"]]
    supplier = moves[-1][1]
    check(
        "ledger: one transaction went through two companies, and nobody of theirs sent it",
        called["transaction_successful"]
        and moves == [*zip((two["first"], two["second"]), (two["second"], supplier), two["amounts"], strict=True)]
        and called["source_account"] != supplier,
        moves,
    )
    page = text("contract/client/README.md")
    for step in ("waits", "customer", "lock", "carried"):
        check(f"client/README.md links to: two companies, {step}", two[step] in page)
        check(f"ledger: two companies, {step}", ask(LEDGER + two[step])["successful"] is True)


def check_by_server(one):
    """The server paid a whole bill, and the next company's contract paid its own supplier in the same transaction."""
    (called,) = ask(LEDGER + one["tx"] + "/operations")["_embedded"]["records"]
    moves = sorted((c["from"], c["amount"]) for c in called["asset_balance_changes"])
    paid, to_next, on = one["amounts"]  # to the supplier, to the next company's contract, and from there
    check(
        "ledger: the server paid through two companies in one transaction",
        called["transaction_successful"]
        and moves == sorted([(one["first"], paid), (one["first"], to_next), (one["second"], on)]),
        moves,
    )


def check_one_payment(one):
    """The customer's money comes in, and the company's approved bills are paid, in one transaction."""
    (called,) = ask(LEDGER + one["tx"] + "/operations")["_embedded"]["records"]
    moves = [
        (c["from"] == one["contract"], c["to"] == one["contract"], c["amount"]) for c in called["asset_balance_changes"]
    ]
    due = [(False, True, one["amounts"][0]), *((True, False, amount) for amount in one["amounts"][1:])]
    check(
        "ledger: a customer paid its invoice and the approved bills with one signature",
        called["transaction_successful"] and moves == due,
        moves,
    )


def check_one_contract(one):
    """One payment of a customer, and the one contract pays everybody in the chain from it."""
    (called,) = ask(LEDGER + one["tx"] + "/operations")["_embedded"]["records"]
    moves = called["asset_balance_changes"]
    check(
        "ledger: one payment of a customer paid five companies below from one contract",
        called["transaction_successful"]
        and sorted(c["amount"] for c in moves) == sorted(one["amounts"])
        and {c["from"] for c in moves[1:]} == {moves[0]["to"]}
        and len({c["to"] for c in moves}) == 6,
        [(c["from"], c["to"], c["amount"]) for c in moves],
    )


def check_three_companies(three):
    """One payment of a customer, and in the same transaction three contracts pay on. The first company keeps the rest."""
    (called,) = ask(LEDGER + three["tx"] + "/operations")["_embedded"]["records"]
    moves = called["asset_balance_changes"]
    check(
        "ledger: one payment of a customer went through three companies' contracts and paid six",
        called["transaction_successful"]
        and [c["amount"] for c in moves] == three["amounts"]
        and len({c["from"] for c in moves}) == 4
        and len({c["to"] for c in moves}) == 6,
        [(c["from"], c["to"], c["amount"]) for c in moves],
    )


def check_ledger(evidence):
    try:
        made = ask(LEDGER + evidence["created"])
        check(
            "ledger: the contract was made from this code",
            made["successful"] and bytes.fromhex(evidence["code_sha256"]) in base64.b64decode(made["envelope_xdr"]),
        )
        paid = evidence["paid"]
        moves = [
            c
            for o in ask(LEDGER + paid["tx"] + "/operations")["_embedded"]["records"]
            for c in o["asset_balance_changes"]
        ]
        check(
            "ledger: that contract paid these amounts",
            [(c["from"], c["amount"]) for c in moves] == [(evidence["contract"], a) for a in paid["amounts"]],
            moves,
        )
        customer = evidence["customer_paid"]
        payment = ask(LEDGER + customer["tx"] + "/operations")["_embedded"]["records"][0]["asset_balance_changes"][0]
        check(
            "ledger: a customer paid this amount with this reference",
            (payment["amount"], unpack(int(payment["destination_muxed_id"])))
            == (customer["amount"], customer["reference"]),
        )
        check_chain(evidence["chain"])
        check_two_companies(evidence["two_companies"])
        check_three_companies(evidence["three_companies"])
        check_one_payment(evidence["one_payment"])
        check_one_contract(evidence["one_contract"])
        if "by_server" in evidence:
            check_by_server(evidence["by_server"])
        for label, tx in evidence["also"].items():
            check(f"ledger: {label}", ask(LEDGER + tx)["successful"] is True)
        for label, tx in evidence["refused"].items():
            check(f"ledger: refused, {label}", ask(LEDGER + tx)["successful"] is False)
    except urllib.error.HTTPError as error:
        check(
            "ledger: the linked transactions are there",
            False,
            f"{error}. Stellar wipes its test network a few times "
            "a year. Run ./start.sh for new ones and put them in server/testnet.json and README.md.",
        )
    except OSError as error:
        check("ledger: the test network answers", False, error)


if __name__ == "__main__":
    known = json.loads(text("server/testnet.json"))
    check_files(text("README.md"), known)
    if "--ledger" in sys.argv[1:]:
        check_ledger(known)
    print(f"{failures} failed" if failures else "Every checked claim holds.")
    sys.exit(bool(failures))
