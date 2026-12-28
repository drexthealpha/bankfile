"""Why a line may or may not be paid. Every line is judged against our records and the ledger."""

import json
import re
import time
from datetime import datetime, timedelta, timezone

from . import rules
from .core import DAY, Part, ask_ledger
from .orders import alike
from .store import now, record_paid

SAME_AMOUNT_DAYS = 90
SAME_NUMBER = ("ledger:", "same:")  # doubts about the invoice number itself: one person alone cannot end them


def plain(numbers):
    """Invoice numbers without zeros in front, and with one sign for those that look alike: INV-7O3 is INV-703."""
    return {re.sub(r"(?<!\d)0+(?=\d)", "", n.translate(str.maketrans("OIL", "011"))) for n in numbers}


class Judging(Part):
    def __init__(self, shared, suppliers, wallets):
        super().__init__(shared)
        self.suppliers, self.wallets = suppliers, wallets
        self.beside = []  # this company's records in another currency

    def check_lines(self, file_id=None):
        """Judge every open line again against our records and the ledger. Safe to call at any time."""
        where, args = ("AND file_id=?", (file_id,)) if file_id else ("", ())
        lines = self.store.all(f"SELECT * FROM lines WHERE state IN ('ready','held') {where} ORDER BY id", *args)
        prepared = []
        for line in lines:
            supplier = self.suppliers.of_account(line["account"], line["name"])
            keys = {self.key(supplier, p): p for p in rules.invoices_of(line["reference"], line["shape"])}
            hidden = {self.key(supplier, r): r for r in self.hidden_in(line)}
            prepared.append((line, supplier, keys, hidden))
        asked = {k for _, _, keys, hidden in prepared for k in (*keys, *hidden)}
        paid = ask_ledger(self.ledger.paid_many, asked)
        linked = ask_ledger(self.ledger.payee_many, {bytes.fromhex(s["payee_hash"]) for _, s, _, _ in prepared})
        risky = ask_ledger(self.wallets.without_backup, set(linked.values()))
        today = now()[:10]
        with self.store.change():
            for line, supplier, keys, hidden in prepared:
                address = linked[bytes.fromhex(supplier["payee_hash"])]
                if address and (supplier["address"], supplier["state"]) != (address, "linked"):
                    # Linked without us knowing how: this supplier is from the time before our records were lost.
                    lost = supplier["state"] in ("new", "invited") and self.store.get("records_lost_at") is not None
                    self.store.run(
                        "UPDATE suppliers SET address=?, state='linked', records_lost=? WHERE id=?",
                        address,
                        lost,
                        supplier["id"],
                    )
                    supplier = self.suppliers.get(supplier["id"])
                inside = [r for k, r in hidden.items() if k not in keys and paid[k].count]
                self._judge(
                    line, supplier, keys, {k: paid[k] for k in keys}, address, today, inside, risky.get(address)
                )

    def key(self, supplier, reference):
        return rules.payment_key(self.company.salt, self.company.id, supplier["id"], reference)

    def _judge(self, line, supplier, keys, paid, address, today, inside, risky):
        """`keys` maps each payment key of the line to the invoice number it stands for, `paid` to the ledger's record.
        `risky`: the cents in the supplier's wallet if it has no backup, else None."""
        fresh = self.store.one("SELECT * FROM lines WHERE id=?", line["id"])
        if fresh["state"] not in ("ready", "held") or (fresh["reference"], fresh["cents"]) != (
            line["reference"],
            line["cents"],
        ):
            return  # changed while we asked the ledger
        names = [k.hex() for k in keys]
        self.store.run("DELETE FROM line_keys WHERE line_id=?", line["id"])
        self.store.db.executemany("INSERT INTO line_keys VALUES(?,?)", [(line["id"], k) for k in names])
        if keys and self._recover_lost_record(line, supplier, paid):
            return
        code, kind, reason = self._hold(line, supplier, keys, paid, address, today, inside, risky) or ("", None, "")
        seq = next(iter(paid.values())).last_seq + 1 if len(paid) == 1 else 1
        self.store.run(
            "UPDATE lines SET state=?, code=?, hold=?, reason=?, supplier_id=?, key=?, keys=?, seq=? WHERE id=?",
            "held" if kind else "ready",
            code,
            kind,
            reason,
            supplier["id"],
            names[0] if names else None,
            json.dumps(names),
            seq,
            line["id"],
        )

    def _hold(self, line, supplier, keys, paid, address, today, inside, risky):
        """Why a line must wait, as (ISO code, kind, plain reason), or None when it is ready."""
        if line["shape"] == "none":
            return "NARR", "reference", "There is no invoice reference. Type it in to release this line."
        doubts = self.doubts(line, supplier, inside)
        known = " " + next(iter(doubts.values())) if doubts else ""
        if line["shape"] == "many":
            return (
                "NARR",
                "many",
                (
                    "The text may name more than one invoice. Split the line, one part for each invoice, "
                    "or type the number if it is only one." + known
                ),
            )
        if line["shape"] == "unclear":
            return (
                "NARR",
                "unclear",
                "The text is not exactly one invoice number. Type the number, or split the line." + known,
            )
        for key, name in keys.items():
            rival = self.store.one(
                "SELECT l.* FROM lines l JOIN line_keys k ON k.line_id=l.id WHERE k.key=? AND l.id<>?"
                " AND (l.state IN ('batched','sending') OR (l.state='ready' AND l.id<?)) ORDER BY l.id LIMIT 1",
                key.hex(),
                line["id"],
                line["id"],
            )
            if rival:
                return (
                    "AM05",
                    "busy",
                    (
                        f"Invoice {name} is already waiting in {self._file(rival)}, line "
                        f"{rival['number']}. Finish or reject that line first."
                    ),
                )
        used = [f"{name} was already paid {self._times(paid[key])}" for key, name in keys.items() if paid[key].count]
        if used and len(keys) > 1:
            return (
                "AM05",
                "many",
                (
                    f"This line pays {len(keys)} invoices, but {' and '.join(used)}. "
                    "Split the line, one part for each invoice, then reject the part that was paid."
                ),
            )
        if used and not self._repeat_allowed(line, *paid.items()):
            return (
                "AM05",
                "repeat",
                self._already_paid(line, *paid.items()),
            )
        if doubts:
            key, reason = next(iter(doubts.items()))
            who = "An approver can release it with a reason."
            if key.startswith(SAME_NUMBER):
                first = self.first_yes(line, key)
                who = "Two approvers must each give a reason."
                who = f"{first} gave a reason. A second approver must give one too." if first else who
            return "AM05", "doubt", f"{reason} {who}"
        if not address:
            if self.suppliers.is_asked(supplier["id"]):
                return "AC01", "supplier", "This supplier has a private link. It is paid once it says there where."
            return (
                "AC01",
                "supplier",
                "Nobody here has paid this account before. The colleague who ordered must say so. If nobody wrote the "
                "order down before this bill came, pay it at your bank.",
            )
        if line["hold"] == "ledger" and line["reason"]:
            return "NARR", "ledger", line["reason"]
        if line["date"] > today:
            return "DT01", "date", f"The file asks to pay on {line['date']}. The line becomes ready on that day."
        if risky is not None and (
            reason := self.wallets.held_reason(risky, line["cents"] + self._on_the_way(line, supplier))
        ):
            return "NARR", "backup", reason
        return None

    @staticmethod
    def first_yes(line, key):
        """The approver who has already said that this doubt is about another invoice, or ""."""
        said = [c.split(":", 2) for c in json.loads(line["cleared"]) if c.startswith("yes:")]
        return next((name for _, name, about in said if about == key), "")

    def _already_paid(self, line, item):
        key, paid = item
        first = self.store.one(
            "SELECT l.* FROM lines l JOIN line_keys k ON k.line_id=l.id WHERE k.key=? AND l.state='paid' ORDER BY l.id",
            key.hex(),
        )
        number = rules.same_number(rules.the_number(line["reference"]))
        named = rules.invoices_of(first["reference"], first["shape"]) if first else []
        before = next((n for n in named if rules.same_number(n) == number), line["reference"])
        pieces = [re.findall(r"[^\W\d_]+|\d+", rules.the_number(text).upper()) for text in (before, line["reference"])]
        other_name = first and rules.normal_reference(first["name"]) != rules.normal_reference(line["name"])
        if pieces[0] != pieces[1] or other_name:  # 1/12 and 11/2, or two suppliers with one account
            return (
                f"{before} of {first['name']} was already paid {self._times(paid)}. This line says "
                f"{line['reference']} of {line['name']}, which counts as the same. If it is another invoice, an approver "
                "lets it through."
            )
        return f"This invoice was already paid {self._times(paid)}. Paying it again needs an approver."

    def _file(self, line):
        return self.store.one("SELECT filename FROM files WHERE id=?", line["file_id"])["filename"]

    def _on_the_way(self, line, supplier):
        """Cents that this supplier will get from lines before this one."""
        return self.store.one(
            "SELECT COALESCE(SUM(cents),0) AS n FROM lines WHERE supplier_id=? AND id<>? AND"
            " (state IN ('batched','sending') OR (state='ready' AND id<?))",
            supplier["id"],
            line["id"],
            line["id"],
        )["n"]

    @staticmethod
    def _times(paid):
        times = "once" if paid.count == 1 else f"{paid.count} times"
        shared = f" together with {paid.joined - 1} other" if paid.joined > 1 else ""
        return f"{times}{shared}, {rules.money(paid.total)} in total"

    @staticmethod
    def _repeat_allowed(line, item):
        key, paid = item
        return line["repeat_by"] and line["key"] == key.hex() and line["seq"] == paid.last_seq + 1

    @staticmethod
    def _own_references(line):
        """The normalised invoice numbers for which this line gets payment keys."""
        return {rules.normal_reference(p) for p in rules.invoices_of(line["reference"], line["shape"])}

    @staticmethod
    def hidden_in(line):
        """References in the line's text. When a person typed the number, the file's own text still counts; when the line
        was split, each part answers only for its own number."""
        text = line["reference"] if line["part"] else f"{line['original_text']} | {line['reference']}"
        return sorted(rules.references_in(text), key=len)  # of two with one code, the longer one is shown

    def doubts(self, line, supplier, hidden_paid):
        """What makes this line look like an earlier payment to the supplier under another reference.
        {who or what it resembles: plain reason}. The same reference is not meant here: that is the same key."""
        doubts = {
            f"ledger:{r}": f"This text contains {r}, which was already paid to this supplier." for r in hidden_paid
        }
        own, hidden = self._own_references(line), set(self.hidden_in(line))
        if supplier["records_lost"] and self.store.get("records_lost_at") > time.time() - SAME_AMOUNT_DAYS * DAY:
            doubts["records"] = "Older records were lost, check this was not paid."
        since = (datetime.now(timezone.utc) - timedelta(days=SAME_AMOUNT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
        expected = self.store.one(
            "SELECT 1 FROM expected WHERE supplier_id=? AND cents=?", supplier["id"], line["cents"]
        )
        others = self.store.all(
            "SELECT l.*, m.at FROM lines l LEFT JOIN movements m ON m.line_id=l.id WHERE l.supplier_id=?"
            " AND NOT (l.file_id=? AND l.number=?)"
            " AND (l.state IN ('paid','batched','sending') OR (l.state='ready' AND l.id<?)) ORDER BY l.id DESC",
            supplier["id"],
            line["file_id"],
            line["number"],
            line["id"],
        )
        numbers = rules.invoices_of(line["reference"], line["shape"])
        for other in others:
            name, theirs = other["reference"], self._own_references(other)
            when = f"paid {other['at'][:10]}" if other["at"] else "not paid yet"
            if {rules.same_number(n) for n in theirs} & {rules.same_number(n) for n in own}:
                continue  # the same key; the ledger's record decides
            if (
                any(rules.nearly(a, b) for a in numbers for b in rules.invoices_of(name, other["shape"]))
                or plain(own) & plain(theirs)
                or theirs & hidden
                or own & rules.references_in(other["original_text"])
            ):
                for shared in theirs & hidden:
                    doubts.pop(f"ledger:{shared}", None)
                doubts[f"same:{other['id']}"] = f"This text and the payment {name}, {when}, name the same number."
            elif any(rules.inside_range(name, n) for n in own):
                doubts[f"line:{other['id']}"] = (
                    f"This invoice may be part of {name}, {when}, if that text means a range."
                )
            elif any(rules.inside_range(line["reference"], n) for n in theirs):
                doubts[f"line:{other['id']}"] = f"If this text means a range, it includes {name}, {when}."
            elif (
                own
                and other["cents"] == line["cents"]
                and not expected
                and (not other["at"] or other["at"].replace(" ", "T") >= since)
            ):
                doubts[f"line:{other['id']}"] = (
                    f"Possible repeat of {name}, {when}. The supplier and the amount are the same."
                )
        doubts |= self._paid_elsewhere(line, supplier, own, own | hidden)
        return {k: v for k, v in doubts.items() if k not in json.loads(line["cleared"])}

    def _paid_elsewhere(self, line, supplier, own, numbers):
        """The same invoice number under another bank account, for a name that is alike or nearly the same amount. For the
        ledger that is another supplier, so the contract cannot see it. Two companies that both have an invoice 1001 stay
        apart: other names and other amounts."""
        doubts = {}
        ask = (
            "SELECT l.*, m.at FROM lines l LEFT JOIN movements m ON m.line_id=l.id WHERE l.supplier_id<>?"
            " AND NOT (l.file_id=? AND l.number=?)"
            " AND (l.state IN ('paid','batched','sending') OR (l.state='ready' AND l.id<?)) ORDER BY l.id DESC"
        )
        found = self.store.all(ask, supplier["id"], line["file_id"], line["number"], line["id"])
        for store in self.beside:
            found += [{**other, "id": f"beside:{other['id']}"} for other in store.all(ask, "", 0, 0, 1 << 62)]
        for other in found:
            near = abs(other["cents"] - line["cents"]) * 10 <= max(other["cents"], line["cents"])
            same, named = alike(other["name"], line["name"]), rules.references_in(other["original_text"])
            if (
                plain(self._own_references(other)) & plain(numbers)
                and (near or same)
                or same
                and plain(named) & plain(own)
            ):
                when = f"was paid {other['at'][:10]}" if other["at"] else "is waiting to be paid"
                doubts[f"same:{other['id']}"] = (
                    f"{other['reference']} {when} to {other['name']} at another bank account or in another currency. "
                    "Call the supplier, on a number that you had before."
                )
        return doubts

    def _recover_lost_record(self, line, supplier, paid):
        """The ledger shows one payment of exactly this line that our records do not know: our records were lost.
        Take the ledger's word and mark this line paid."""
        for key, record in paid.items():
            known = self.store.one(
                "SELECT 1 FROM movements m JOIN line_keys k ON k.line_id=m.line_id WHERE k.key=?", key.hex()
            )
            busy = self.store.one(
                "SELECT 1 FROM lines l JOIN line_keys k ON k.line_id=l.id WHERE k.key=?"
                " AND l.state IN ('batched','sending')",
                key.hex(),
            )
            if known or busy or (record.count, record.joined, record.total) != (1, len(paid), line["cents"]):
                return False
        names, payee = [k.hex() for k in paid], bytes.fromhex(supplier["payee_hash"])
        found = {ask_ledger(self.ledger.find_payment, payee, k, 1) for k in paid}
        if len(found) > 1:
            return False
        self.store.run(
            "UPDATE lines SET supplier_id=?, key=?, keys=?, seq=1 WHERE id=?",
            supplier["id"],
            names[0],
            json.dumps(names),
            line["id"],
        )
        record_paid(self.store, line["id"], found.pop())
        self.store.note("server", f"found line {line['number']} of file {line['file_id']} already paid on the ledger")
        return True
