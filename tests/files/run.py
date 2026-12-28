"""Sends the 20 public payment files through the server's own upload step and compares every line with truth.py.

usage: python3 run.py FILESDIR SERVERDIR        needs the server's requirements; no network, nothing is paid

Each file gets a fresh company whose account is the file's paying account, whose currency is the one most lines use, and
whose suppliers all have a linked address. So only the file itself can cause a hold or a refusal. A hold is right only if
its reason is a fact that the second reader confirms.
"""

import collections
import json
import re
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(Path(sys.argv[2]).resolve()), str(HERE)] if len(sys.argv) == 3 else sys.exit(__doc__)
import truth

from bankfile import rules
from bankfile.ledger import Ledger, Paid
from bankfile.service import Company, Service
from bankfile.store import Store
from bankfiles import pain001

ADDRESS = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"


class LinkedLedger(Ledger):
    """Nothing was paid yet, and every supplier is linked."""

    def is_open(self):
        return True

    def paid(self, key):
        return Paid(0, 0, 0)

    def payee(self, payee):
        return ADDRESS


def reason_is_true(line, others, reason, currency):
    """Whether a reason that the server gives for one line is a fact in the file. `others`: the lines before this one."""
    text = truth.reference(line)
    numbers = [word for word in text.split() if re.search("[0-9]", word)]
    same_payee = [o for o in others if o["account"] == line["account"]]
    facts = {
        "currency is": line["currency"] != currency,
        "not a transfer": line["method"] not in ("TRF", "TRA"),
        "no plain amount": not line["amount"],
        "no invoice reference": not re.search("[A-Za-z0-9]", text),
        "check digits": bool(line["iban"]) and not truth.iban_fits(line["iban"]),
        "account number is missing": not line["account"],
        "more than one invoice": len(numbers) > 1 or len(set(line["invoices"] or line["creditor_refs"])) > 1,
        "not exactly one invoice number": len(text.split()) > 1 or not numbers,
        "already waiting": any(truth.reference(o) == text for o in same_payee),
        "Possible repeat": any(o["amount"] == line["amount"] for o in same_payee),
    }
    return any(words in reason and fact for words, fact in facts.items())


def refusal_is_true(file, reason):
    """The same for a reason to refuse the whole file."""
    if "holds" in reason and "payments but" in reason:
        return file["says_count"].lstrip("0") != str(file["count"])
    if "add up to" in reason:
        said = re.search(r"add up to (\S+?)\.?$", reason)[1]
        return Decimal(file["says_total"]) != file["total"] and Decimal(said) == file["total"]
    return "not a payment file we read" in reason and file["space"] not in pain001.VERSIONS


def differences(got, line):
    """{field: (what the server read, what the second reader read)} where they differ."""
    pairs = {
        "amount": (got["amount_text"], line["amount"]),
        "currency": (got["currency"], line["currency"]),
        "name": (got["name"], line["name"]),
        "account": (got["account"], rules.normal_account(line["account"])),
        "end_to_end_id": (got["end_to_end_id"], line["end_to_end_id"]),
        "reference": (got["reference"], truth.reference(line)),
    }
    if line["amount"] and got["cents"] is not None:
        pairs["cents"] = (Decimal(got["cents"]) / 100, Decimal(line["amount"]))
    return {field: pair for field, pair in pairs.items() if pair[0] != pair[1]}


def judge(name, data, folder):
    """(verdict, why, [one text for each line])"""
    file = truth.read(data)
    currencies = collections.Counter(line["currency"] for line in file["lines"] if line["currency"])
    currency = currencies.most_common(1)[0][0] if currencies else "EUR"
    account = rules.normal_account(min(file["debtors"], default=""))
    store = Store(folder / f"{name}.db")
    store.put("opened", True)  # or the server would think that it had lost its records
    service = Service(store, LinkedLedger(), Company("t", "Test", account, currency, 10**12, b"s" * 32))
    try:
        file_id = service.files.upload("test", name, data)
    except Exception as e:  # a crash is a result here
        return "FAILED", f"crash {type(e).__name__}: {e}", []
    row = store.one("SELECT * FROM files WHERE id=?", file_id)
    if row["state"] == "refused":
        if not refusal_is_true(file, row["reason"]):
            return "FAILED", row["reason"], []
        return "GAP" if "not a payment file we read" in row["reason"] else "REFUSED", row["reason"], []

    got = store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number", file_id)
    wrong, texts, states = len(got) != len(file["lines"]), [], set()
    for at, (read, line) in enumerate(zip(got, file["lines"])):
        different = differences(read, line)
        true = read["state"] == "ready" or reason_is_true(line, file["lines"][:at], read["reason"], currency)
        wrong |= bool(different) or not true
        states.add(read["state"])
        texts.append(
            f"line {read['number']}: {read['amount_text']} {read['currency']} | {read['name']} | {read['account']} | "
            f"{read['reference'] or '-'} | {read['state']} {read['reason']}"
            + (f" WRONG {different}" if different else "")
            + ("" if true else " REASON NOT TRUE")
        )
    kind = "FAILED" if wrong else {("ready",): "READ", ("refused",): "REFUSED"}.get(tuple(states), "HELD")
    return kind, f"{len(got)} lines, company currency {currency}, format notes {len(json.loads(row['notes']))}", texts


def main():
    count = collections.Counter()
    with tempfile.TemporaryDirectory() as folder:
        for known in json.loads((HERE / "files.json").read_text()):
            kind, why, lines = judge(known["name"], (Path(sys.argv[1]) / known["name"]).read_bytes(), Path(folder))
            count[kind] += 1
            print(f"{kind:8} {known['name']}: {why}", *(f"           {line}" for line in lines), sep="\n")
    print(
        "\nTotals:",
        dict(count),
        "| HELD: some lines wait for a person, for a true reason",
        "| GAP: a true refusal, but of a version we could read",
    )
    return bool(count["FAILED"])


if __name__ == "__main__":
    sys.exit(main())
