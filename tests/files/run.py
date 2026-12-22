"""Send the 20 public payment files through the server's own upload step and compare every line with truth.py.
usage: python3 run.py FILESDIR SERVERDIR        needs the server's requirements; no network, nothing is paid.
Each file gets a fresh company whose account is the file's paying account, whose currency is the one most lines use,
and whose suppliers all have a linked address. So only the file itself can cause a hold or a refusal."""
import collections
import json
import pathlib
import re
import sys
import tempfile
from decimal import Decimal

HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(pathlib.Path(sys.argv[2]).resolve()), str(HERE)]
import truth  # noqa: E402
from bankfile import rules  # noqa: E402
from bankfile.ledger import Paid  # noqa: E402
from bankfile.service import Company, Service  # noqa: E402
from bankfile.store import Store  # noqa: E402

ADDRESS = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"


class LinkedLedger:
    """Nothing paid yet, every supplier linked."""
    def is_open(self): return True
    def paid_many(self, keys): return {k: Paid(0, 0, 0) for k in keys}
    def payee_many(self, payees): return {p: ADDRESS for p in payees}


def line_reason_true(line, reason, currency):
    checks = (("currency is", line["currency"] != currency), ("not a transfer", line["method"] not in ("TRF", "TRA")),
              ("no plain amount", not line["amount"]), ("no invoice reference", not rules.normal_reference(truth.reference(line))),
              ("check digits", bool(line["iban"]) and not truth.iban_fits(line["iban"])),
              ("account number is missing", not line["account"]),
              ("more than one invoice", len(set(line["invoices"] or line["creditor_refs"])) > 1))
    return any(text in reason and fact for text, fact in checks)


def file_reason_true(t, reason, versions):
    if "holds" in reason and "payments but" in reason:
        return t["says_count"].lstrip("0") != str(t["count"])
    if "add up to" in reason:
        said = re.search(r"add up to (\S+?)\.?$", reason)[1]
        return Decimal(t["says_total"]) != t["total"] and Decimal(said) == t["total"]
    if "not a payment file we read" in reason:
        return t["space"].rsplit(":", 1)[-1] not in versions
    return False


def judge(name, data):
    t = truth.read(data)
    currency = collections.Counter(l["currency"] for l in t["lines"] if l["currency"]).most_common(1)
    currency = currency[0][0] if currency else "EUR"
    store = Store(pathlib.Path(tempfile.mkdtemp()) / "t.db")
    company = Company("t", "Test", rules.normal_account(min(t["debtors"], default="")), currency, 10 ** 12, b"s" * 32)
    service = Service(store, LinkedLedger(), company)
    try:
        file_id = service.upload("test", name, data)
    except Exception as e:  # a crash is a result here
        return "FAILED", f"crash {type(e).__name__}: {e}", []
    row = store.one("SELECT * FROM files WHERE id=?", file_id)
    if row["state"] == "refused":
        from readers import pain001
        kind = "REFUSED" if file_reason_true(t, row["reason"], pain001.VERSIONS) else "FAILED"
        if kind == "REFUSED" and "we read" in row["reason"]:
            kind = "GAP"
        return kind, row["reason"], []
    got, detail, states = store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number", file_id), [], set()
    wrong = len(got) != len(t["lines"])
    for g, l in zip(got, t["lines"]):
        pairs = {"amount": (g["amount_text"], l["amount"]), "currency": (g["currency"], l["currency"]),
                 "name": (g["name"], l["name"]), "account": (g["account"], rules.normal_account(l["account"])),
                 "end_to_end_id": (g["end_to_end_id"], l["end_to_end_id"]), "reference": (g["reference"], truth.reference(l))}
        if l["amount"] and g["cents"] is not None:
            pairs["cents"] = (Decimal(g["cents"]) / 100, Decimal(l["amount"]))
        bad = {k: v for k, v in pairs.items() if v[0] != v[1]}
        true = g["state"] == "ready" or line_reason_true(l, g["reason"], currency)
        wrong |= bool(bad) or not true
        states.add(g["state"])
        detail.append(f"line {g['number']}: {g['amount_text']} {g['currency']} | {g['name']} | {g['account']} | "
                      f"{g['reference'] or '-'} | {g['state']} {g['reason']}" + (f" WRONG {bad}" if bad else "")
                      + ("" if true else " REASON NOT TRUE"))
    kind = "FAILED" if wrong else "READ" if states == {"ready"} else "REFUSED" if states == {"refused"} else "HELD"
    return kind, f"{len(got)} lines, company currency {currency}, format notes {len(json.loads(row['notes']))}", detail


def main():
    count = collections.Counter()
    for f in json.loads((HERE / "files.json").read_text()):
        kind, reason, detail = judge(f["name"], (pathlib.Path(sys.argv[1]) / f["name"]).read_bytes())
        count[kind] += 1
        print(f"{kind:8} {f['name']}: {reason}", *(f"           {d}" for d in detail), sep="\n")
    print("\nTotals:", dict(count), "| GAP is a true refusal, but of a version we could read")


if __name__ == "__main__":
    main()
