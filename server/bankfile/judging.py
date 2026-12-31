"""Why a line may or may not be paid. Every line is judged against our records and the ledger."""

from __future__ import annotations

import json
import re
import time
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from . import rules
from .core import DAY, Part, ask_ledger
from .orders import alike
from .store import record_paid

if TYPE_CHECKING:
    from sqlite3 import Row

    from .core import Shared
    from .ledger import Paid
    from .store import Store
    from .suppliers import Suppliers

SAME_AMOUNT_DAYS = 90
SAME_NUMBER = ("ledger:", "same:")  # doubts about the invoice number itself: one person alone cannot end them

EARLIER = (
    "SELECT l.*, (SELECT MAX(at) FROM movements WHERE line_id=l.id) AS at FROM lines l WHERE l.supplier_id{}?"
    " AND NOT (l.file_id=? AND l.number=?)"
    " AND (l.state IN ('paid','batched','sending') OR (l.state='ready' AND l.id<?)) ORDER BY l.id DESC"
)
MOST_DAYS = 170  # an approval lasts 180 days at most
Case = namedtuple("Case", "line supplier keys paid address doubts")


def plain(numbers: set) -> set:
    """Invoice numbers without zeros in front, and with one sign for those that look alike: INV-7O3 is INV-703."""
    return {re.sub(r"(?<!\d)0+(?=\d)", "", n.translate(str.maketrans("OIL", "011"))) for n in numbers}


def due(line: Row) -> int:
    """The second that the file asks to pay on, and that approvers sign. A day without an hour begins at midnight UTC."""
    return int(datetime.fromisoformat(line["date"]).replace(tzinfo=timezone.utc).timestamp()) if line["date"] else 0


class Judging(Part):
    def __init__(self, shared: Shared, suppliers: Suppliers) -> None:
        super().__init__(shared)
        self.suppliers = suppliers
        self.beside: list[Store] = []  # this company's records in another currency

    def check_lines(self, file_id: int | None = None) -> None:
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
        with self.store.change():
            for line, supplier, keys, hidden in prepared:
                address = linked[bytes.fromhex(supplier["payee_hash"])]
                if address and (supplier["address"], supplier["state"]) != (address, "linked"):
                    # From before our records were lost.
                    lost = supplier["state"] in ("new", "invited") and self.store.get("records_lost_at") is not None
                    self.store.run(
                        "UPDATE suppliers SET address=?, state='linked', records_lost=? WHERE id=?",
                        address,
                        lost,
                        supplier["id"],
                    )
                    supplier = self.suppliers.get(supplier["id"])
                inside = [r for k, r in hidden.items() if k not in keys and paid[k].count]
                self._judge(line, supplier, keys, {k: paid[k] for k in keys}, address, inside)

    def key(self, supplier: Row, reference: str) -> bytes:
        return rules.payment_key(self.company.salt, self.company.id, supplier["id"], reference)

    def _judge(self, line: Row, supplier: Row, keys: dict, paid: dict, address: str | None, inside: list) -> None:
        """`keys` maps each payment key of the line to the invoice number it stands for, `paid` to the ledger's record."""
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
        code, kind, reason = self._hold(line, supplier, keys, paid, address, inside) or ("", None, "")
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

    def _hold(
        self, line: Row, supplier: Row, keys: dict, paid: dict, address: str | None, inside: list
    ) -> tuple[str, str, str] | None:
        """The first rule that stops this line, as (ISO code, kind, plain reason), or None when it is ready."""
        case = Case(line, supplier, keys, paid, address, self.doubts(line, supplier, inside))
        # A repeat comes before the address, so that nobody is asked for a link because of a paid bill.
        rules_in_order = (
            self._unclear_number,
            self._waits_elsewhere,
            self._paid_before,
            self._looks_paid,
            self._unknown_account,
            self._not_now,
        )
        return next((found for rule in rules_in_order if (found := rule(case))), None)

    @staticmethod
    def _unclear_number(case: Case) -> tuple[str, str, str] | None:
        known = " " + next(iter(case.doubts.values())) if case.doubts else ""
        said = {
            "none": ("reference", "There is no invoice reference. Type it in to release this line."),
            "many": (
                "many",
                "The text may name more than one invoice. Split the line, one part for each invoice, "
                "or type the number if it is only one." + known,
            ),
            "unclear": (
                "unclear",
                "The text is not exactly one invoice number. Type the number, or split the line." + known,
            ),
        }.get(case.line["shape"])
        return said and ("NARR", *said)

    def _waits_elsewhere(self, case: Case) -> tuple[str, str, str]:
        for key, name in case.keys.items():
            rival = self.store.one(
                "SELECT l.* FROM lines l JOIN line_keys k ON k.line_id=l.id WHERE k.key=? AND l.id<>?"
                " AND (l.state IN ('batched','sending') OR l.hold='bank' OR (l.state='ready' AND l.id<?)) ORDER BY l.id LIMIT 1",
                key.hex(),
                case.line["id"],
                case.line["id"],
            )
            if rival:
                return (
                    "AM05",
                    "busy",
                    f"Invoice {name} {'was paid at your bank' if rival['hold'] else 'is already waiting'}: "
                    f"{self._file(rival)}, line {rival['number']}. "
                    "Finish or reject one of them first.",
                )

    def _paid_before(self, case: Case) -> tuple[str, str, str]:
        keys, paid = case.keys, case.paid
        used = [f"{name} was already paid {self._times(paid[key])}" for key, name in keys.items() if paid[key].count]
        if used and len(keys) > 1:
            return (
                "AM05",
                "many",
                f"This line pays {len(keys)} invoices, but {' and '.join(used)}. "
                "Split the line, one part for each invoice, then reject the part that was paid.",
            )
        if used and not self._repeat_allowed(case.line, *paid.items()):
            return "AM05", "repeat", self._already_paid(case.line, *paid.items())

    def _looks_paid(self, case: Case) -> tuple[str, str, str]:
        for key, reason in case.doubts.items():
            who = "An approver can release it with a reason."
            if key.startswith(SAME_NUMBER):
                first = self.first_yes(case.line, key)
                who = "Two approvers must each give a reason."
                who = f"{first} gave a reason. A second approver must give one too." if first else who
            return "AM05", "doubt", f"{reason} {who}"

    def _unknown_account(self, case: Case) -> Any:
        if case.address:
            return None
        if self.suppliers.is_asked(case.supplier["id"]):
            return "AC01", "supplier", "Waiting for the supplier to say on its private link where to be paid."
        return (
            "AC01",
            "supplier",
            "We have never paid this account. The colleague who ordered must confirm it. No order "
            "added before this bill came? Then pay it at your bank.",
        )

    def _not_now(self, case: Case) -> tuple[str, str, str]:
        """Nothing is wrong with the bill, but it cannot be paid today."""
        line = case.line
        if line["hold"] == "ledger" and line["reason"]:
            return "NARR", "ledger", line["reason"]
        if due(line) > time.time() + MOST_DAYS * DAY:
            return "DT01", "date", f"The file asks to pay on {line['date']}, too far ahead for an approval. It waits."

    @staticmethod
    def first_yes(line: Row, key: str) -> str:
        """The approver who has already said that this doubt is about another invoice, or ""."""
        said = [c.split(":", 2) for c in json.loads(line["cleared"]) if c.startswith("yes:")]
        return next((name for _, name, about in said if about == key), "")

    def _already_paid(self, line: Row, item: tuple[bytes, Paid]) -> str:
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

    def _file(self, line: Row) -> str:
        return self.store.one("SELECT filename FROM files WHERE id=?", line["file_id"])["filename"]

    @staticmethod
    def _times(paid: Paid) -> str:
        times = "once" if paid.count == 1 else f"{paid.count} times"
        shared = f" together with {paid.joined - 1} other" if paid.joined > 1 else ""
        return f"{times}{shared}, {rules.money(paid.total)} in total"

    @staticmethod
    def _repeat_allowed(line: Row, item: tuple[bytes, Paid]) -> bool | None:
        key, paid = item
        return line["repeat_by"] and line["key"] == key.hex() and line["seq"] == paid.last_seq + 1

    @staticmethod
    def _own_references(line: Row | dict) -> set:
        """The normalised invoice numbers for which this line gets payment keys."""
        return {rules.normal_reference(p) for p in rules.invoices_of(line["reference"], line["shape"])}

    @staticmethod
    def hidden_in(line: Row) -> list:
        """References in the line's text. A part of a split line has only its own."""
        text = line["reference"] if line["part"] else f"{line['original_text']} | {line['reference']}"
        return sorted(rules.references_in(text), key=len)  # of two with one code, the longer one is shown

    def doubts(self, line: Row, supplier: Row, hidden_paid: list) -> dict:
        """What makes this line look like an earlier payment to the supplier under another reference: {what: reason}."""
        doubts = {
            f"ledger:{r}": f"This text contains {r}, which was already paid to this supplier." for r in hidden_paid
        }
        own, hidden = self._own_references(line), set(self.hidden_in(line))
        if supplier["records_lost"] and self.store.get("records_lost_at") > time.time() - SAME_AMOUNT_DAYS * DAY:
            doubts["records"] = "Older records were lost, check this was not paid."
        for other in self.store.all(EARLIER.format("="), *self._except(line, supplier["id"])):
            theirs = self._own_references(other)
            if {rules.same_number(n) for n in theirs} & {rules.same_number(n) for n in own}:
                continue  # the same key; the ledger's record decides
            if self._names_the_same(line, other, own, theirs, hidden):
                for shared in theirs & hidden:
                    doubts.pop(f"ledger:{shared}", None)
                when = self._when(other)
                doubts[f"same:{other['id']}"] = (
                    f"This text and the payment {other['reference']}, {when}, name the same number."
                )
            elif reason := self._range_or_amount(line, other, own, theirs):
                doubts[f"line:{other['id']}"] = reason
        doubts |= self._paid_elsewhere(line, supplier, own, own | hidden)
        return {k: v for k, v in doubts.items() if k not in json.loads(line["cleared"])}

    @staticmethod
    def _except(line: Row, supplier_id: str) -> tuple[str, int, int, int]:
        return supplier_id, line["file_id"], line["number"], line["id"]

    @staticmethod
    def _when(other: Row) -> str:
        return f"paid {other['at'][:10]}" if other["at"] else "not paid yet"

    @staticmethod
    def _names_the_same(line: Row, other: Row, own: set, theirs: set[str], hidden: set) -> bool | set:
        numbers = rules.invoices_of(line["reference"], line["shape"])
        return (
            any(rules.nearly(a, b) for a in numbers for b in rules.invoices_of(other["reference"], other["shape"]))
            or plain(own) & plain(theirs)
            or theirs & hidden
            or own & rules.references_in(other["original_text"])
        )

    def _range_or_amount(self, line: Row, other: Row, own: set, theirs: set[str]) -> str:
        name, when = other["reference"], self._when(other)
        if any(rules.inside_range(name, n) for n in own):
            return f"This invoice may be part of {name}, {when}, if that text means a range."
        if any(rules.inside_range(line["reference"], n) for n in theirs):
            return f"If this text means a range, it includes {name}, {when}."
        since = (datetime.now(timezone.utc) - timedelta(days=SAME_AMOUNT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
        recent = not other["at"] or other["at"].replace(" ", "T") >= since
        if own and recent and other["cents"] == line["cents"]:
            return f"Possible repeat of {name}, {when}. The supplier and the amount are the same."

    def _paid_elsewhere(self, line: Row, supplier: Row, own: set, numbers: set) -> dict:
        """The same invoice number under another bank account, for a name that is alike or nearly the same amount."""
        doubts = {}
        ask = EARLIER.format("<>")
        found = self.store.all(ask, *self._except(line, supplier["id"]))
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

    def _recover_lost_record(self, line: Row, supplier: Row, paid: dict) -> bool:
        """The ledger shows a payment of this line that our records lost: mark it paid."""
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
