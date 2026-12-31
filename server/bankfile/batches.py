"""Batches that wait for approval."""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any

from . import rules
from .core import DAY, Part, Problem, ask_ledger
from .judging import due
from .ledger import Aside, PayLine

if TYPE_CHECKING:
    from sqlite3 import Row

    from .core import Shared
    from .judging import Judging

APPROVAL_DAYS = 7


class Batches(Part):
    def __init__(self, shared: Shared, judging: Judging) -> None:
        super().__init__(shared)
        self.judging = judging

    def _pay_line(self, line: Row) -> PayLine:
        supplier = self.store.one("SELECT * FROM suppliers WHERE id=?", line["supplier_id"])
        return PayLine(
            tuple(bytes.fromhex(k) for k in json.loads(line["keys"])),
            line["seq"],
            bytes.fromhex(supplier["payee_hash"]),
            line["cents"],
            supplier["address"],
            due(line),
        )

    def make(self, who: str, file_id: int) -> int:
        """Freeze the ready lines of a file and ask for approval."""
        self.judging.check_lines(file_id)
        with self.store.change():
            lines = self.store.all(
                "SELECT * FROM lines WHERE file_id=? AND state='ready' ORDER BY number, part", file_id
            )
            if not lines:
                raise Problem("No line of this file is ready.")
            pay_lines = [self._pay_line(line) for line in lines]
            root = self.ledger.batch_root(pay_lines)
            total = sum(p.cents for p in pay_lines)
            needed = 2 if total > ask_ledger(self.ledger.left_for_one) else 1
            seen = ask_ledger(self.ledger.batch, root)  # the same lines may still be approved from an earlier try
            expires = (
                seen.expires
                if seen and seen.live
                else max(int(time.time()), *(p.due for p in pay_lines)) + APPROVAL_DAYS * DAY
            )
            if seen and not seen.live and expires == seen.expires:
                expires += 1  # or this list would look like the cancelled one
            batch_id = self.store.run(
                "INSERT INTO batches(file_id, root, total, count, expires, approvals_needed, created_by, state)"
                " VALUES(?,?,?,?,?,?,?,'waiting')",
                file_id,
                root.hex(),
                total,
                len(lines),
                expires,
                needed,
                who,
            ).lastrowid
            self.store.run(
                "UPDATE lines SET state='batched', batch_id=? WHERE file_id=? AND state='ready'", batch_id, file_id
            )
            for position, line in enumerate(lines):
                self.store.run(
                    "INSERT INTO batch_lines VALUES(?,?,?,?)",
                    batch_id,
                    position,
                    line["id"],
                    json.dumps(
                        [
                            json.loads(line["keys"]),
                            line["seq"],
                            pay_lines[position].payee.hex(),
                            line["cents"],
                            pay_lines[position].address,
                            pay_lines[position].due,
                        ]
                    ),
                )
            self.store.note(who, f"sent payment list {batch_id} for approval, {rules.money(total)} in all")
        self.read(batch_id)
        return batch_id

    def send_ready(self, file_id: int | None = None) -> None:
        """Send what is ready, unless the clerk still has something to do in this file. The rest goes later, in its own batch."""
        with self.shared.one_at_a_time:  # one at a time, or two would send the same lines
            files = self.store.all(
                "SELECT f.id, f.uploaded_by FROM files f WHERE (? IS NULL OR f.id=?)"
                " AND EXISTS (SELECT 1 FROM lines WHERE file_id=f.id AND state='ready')"
                " AND NOT EXISTS (SELECT 1 FROM lines WHERE file_id=f.id AND state='held' AND hold IN ('reference','many','unclear'))",
                *(file_id, file_id),
            )
            for file in files:
                self.make(file["uploaded_by"], file["id"])

    def lines(self, batch_id: int) -> dict[int, PayLine]:
        """{line id: PayLine} exactly as frozen when the batch was made."""
        result = {}
        for row in self.store.all("SELECT * FROM batch_lines WHERE batch_id=? ORDER BY position", batch_id):
            keys, seq, payee, cents, address, day = json.loads(row["frozen"])
            result[row["line_id"]] = PayLine(
                tuple(bytes.fromhex(k) for k in keys), seq, bytes.fromhex(payee), cents, address, day
            )
        return result

    def approved_line(self, line_id: int) -> Row:
        """A line that is approved and waits for its day."""
        found = self.store.one(
            "SELECT l.*, b.root FROM lines l JOIN batches b ON b.id=l.batch_id"
            " WHERE l.id=? AND l.state='batched' AND b.state='approved'",
            line_id,
        )
        if not found:
            raise Problem("This bill does not wait for its day any more.")
        return found

    def draft_bill(self, action: str, signers: list[str] | None, line_id: int, **what: Any) -> dict:
        line, frozen = self.approved_line(line_id), self.lines(self.approved_line(line_id)["batch_id"])
        if not signers:  # the supplier. What is left of a bill it paid with is its own wherever it is paid now
            moved = ask_ledger(self.ledger.payee, frozen[line_id].payee) if self.passed_on(line_id) else None
            signers = [moved or frozen[line_id].address]
        root, all_lines = bytes.fromhex(line["root"]), list(frozen.values())
        return ask_ledger(self.ledger.draft_bill, action, signers, root, frozen[line_id], all_lines, **what)

    def offered(self, line_id: int) -> int:
        """Cents that the supplier takes for this bill now, 0 without an offer."""
        return 0 if self.passed_on(line_id) else self.store.get(f"offer {line_id}", 0)

    def passed_on(self, line_id: int | str) -> list:
        """Who is paid with this bill: [{"to": address, "cents": how much, "tx": the payment, "" before it, "locked": whether
        the contract keeps the money for it}]."""
        return self.store.get(f"passed on {line_id}", [])

    def of_key(self, key: str) -> Row | None:
        """The line of a bill that paid somebody, if there is one."""
        rows = self.store.all("SELECT * FROM lines WHERE key=? ORDER BY id DESC", key)
        return next((row for row in rows if self.passed_on(row["id"])), None)

    def read_parts(self, line_id: int | str, tx: str = "") -> tuple[Row, Aside]:
        """Copy from the ledger who gets a part of a bill. `tx`: the payment of those that were just paid."""
        line = self.store.one("SELECT * FROM lines WHERE id=?", line_id)
        aside = ask_ledger(self.ledger.set_aside, bytes.fromhex(line["key"])) or Aside(0, {})
        batch = self.store.one("SELECT root FROM batches WHERE id=?", line["batch_id"])
        if not aside.locked and (not batch or batch["root"] != aside.root):
            aside = Aside(0, {})  # it waited for its money when the company cancelled
        known = self.passed_on(line_id)
        paid = [part for part in known if part["tx"]]
        if aside.sent > sum(part["cents"] for part in paid):
            tx = tx or (line["state"] == "paid" and line["tx"]) or "asked for by somebody else"
            paid += [part | {"tx": tx} for part in known if not part["tx"] and part["to"] not in aside.parts]
        self.store.put(
            f"passed on {line_id}",
            paid + [{"to": to, "cents": cents, "tx": "", "locked": aside.locked} for to, cents in aside.parts.items()],
        )
        return line, aside

    def room(self, line_id: int) -> int:
        """Cents that the supplier of this bill can still pay others with, for all its bills together."""
        ask = "SELECT payee_hash FROM suppliers s JOIN lines l ON l.supplier_id=s.id WHERE l.id=?"
        payee = bytes.fromhex(self.store.one(ask, line_id)["payee_hash"])
        now, most = ask_ledger(self.ledger.aside_of, payee)
        return max(0, most - now)

    def free(self) -> Any:
        """Cents that the account holds now, besides what is set aside."""
        return max(0, ask_ledger(self.ledger.balance) - ask_ledger(self.ledger.all_aside))

    def promised(self, batch_id: int) -> list:
        """Unpaid bills of a batch that money is locked for. They are paid also when their approval ends."""
        rows = self.store.all("SELECT id FROM lines WHERE batch_id=? AND state='batched'", batch_id)
        return [row["id"] for row in rows if any(part.get("locked") for part in self.passed_on(row["id"]))]

    def limits(self) -> list[dict]:
        """Each supplier that could lock money of the company, or was allowed to: how much is locked and allowed, who asked
        to allow more, and its approved bills with a later day. The company sees this before it signs a limit."""
        bills = self.to_lock()
        ids = {bill["supplier_id"] for bill in bills}
        rows = self.store.all("SELECT name FROM settings WHERE name LIKE 'asked to allow %'")
        ids |= {row["name"].removeprefix("asked to allow ") for row in rows}
        found = []
        for supplier in self.store.all("SELECT * FROM suppliers ORDER BY name, id"):
            if supplier["id"] in ids:
                now, most = ask_ledger(self.ledger.aside_of, bytes.fromhex(supplier["payee_hash"]))
                found.append(
                    {"id": supplier["id"], "name": supplier["name"], "now": now, "most": most}
                    | {"asked": self.store.get(f"asked to allow {supplier['id']}")}
                    | {"bills": [bill for bill in bills if bill["supplier_id"] == supplier["id"]]}
                )
        return found

    def to_lock(self) -> list[dict]:
        """The approved bills with a later day or hour: what suppliers could lock, and for how long."""
        now, bills = int(time.time()), []
        for line in self.store.all(
            "SELECT l.id, l.supplier_id, l.reference, l.cents, l.date FROM lines l JOIN batches b ON b.id=l.batch_id"
            " WHERE l.state='batched' AND b.state='approved' AND l.date IS NOT NULL ORDER BY l.date, l.id"
        ):
            days = -((now - due(line)) // DAY)  # a day that has begun counts whole
            if days > 0:
                locked = sum(p["cents"] for p in self.passed_on(line["id"]) if p.get("locked") and not p["tx"])
                bills.append(dict(line) | {"days": days, "locked": locked})
        return bills

    def get(self, batch_id: int) -> Row:
        batch = self.store.one("SELECT * FROM batches WHERE id=?", batch_id)
        if not batch:
            raise Problem("There is no such batch.")
        return batch

    def read(self, batch_id: int) -> Row:
        """Copy the approvals of a batch from the ledger and move the batch on. Returns the batch."""
        batch = self.get(batch_id)
        if batch["state"] not in ("waiting", "approved"):
            return batch
        view = ask_ledger(self.ledger.batch, bytes.fromhex(batch["root"]))
        live = view.approvers if view and view.live else ()
        # The first approval fixes how many must approve. Until then it depends on what one person approved lately.
        needed = view.needs_two if live else batch["total"] > ask_ledger(self.ledger.left_for_one)
        linked = ask_ledger(
            self.ledger.for_each, self.ledger.linked_by, {p.payee for p in self.lines(batch_id).values()}
        )
        linkers = sorted({who for who in linked.values() if who})
        needed = needed or (len(live) == 1 and live[0] in linkers)  # who ordered cannot pay it alone
        known = {a["address"] for a in self.store.all("SELECT address FROM approvals WHERE batch_id=?", batch_id)}
        gone = known - set(ask_ledger(self.ledger.approvers)) if known - set(live) else ()
        with self.store.change() as db:
            db.execute(
                "UPDATE batches SET approvals_needed=?, linkers=? WHERE id=?",
                (1 + needed, json.dumps(linkers), batch_id),
            )
            batch = self.get(batch_id)
            db.executemany("DELETE FROM approvals WHERE batch_id=? AND address=?", [(batch_id, a) for a in gone])
            for address in live:
                user = self.store.one("SELECT name FROM users WHERE address=?", address)
                db.execute(
                    "INSERT OR IGNORE INTO approvals(batch_id, address, who) VALUES(?,?,?)",
                    (batch_id, address, user["name"] if user else address),
                )
            if view and not view.live and view.expires == batch["expires"]:
                self._close(batch_id, "cancelled" if view.cancelled else "expired")
            elif batch["expires"] <= time.time():
                self._close(batch_id, "expired")
            elif len(live) >= batch["approvals_needed"]:
                db.execute("UPDATE batches SET state='approved' WHERE id=? AND state='waiting'", (batch_id,))
            elif gone:  # someone who approved it is no longer an approver, so another person must
                db.execute("UPDATE batches SET state='waiting', problem=NULL WHERE id=?", (batch_id,))
        return self.get(batch_id)

    def _close(self, batch_id: int, state: str) -> None:
        """End a batch. Lines that were not sent go back to be judged again."""
        if self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND state='sending'", batch_id):
            return
        kept = self.promised(batch_id) if state == "expired" else []
        for row in self.store.all("SELECT id FROM lines WHERE batch_id=? AND state='batched'", batch_id):
            self.store.put(f"offer {row['id']}", 0)
            if parts := self.passed_on(row["id"]):  # those that wait for their money end with the approval
                self.store.put(f"passed on {row['id']}", [p for p in parts if p["tx"] or p["locked"]])
        self.store.run(
            "UPDATE lines SET state='held', hold=NULL, reason='', batch_id=NULL WHERE batch_id=? AND state='batched'"
            " AND id NOT IN (SELECT value FROM json_each(?))",
            batch_id,
            json.dumps(kept),
        )
        self.store.run("UPDATE batches SET state=? WHERE id=?", "approved" if kept else state, batch_id)

    def withdraw(self, who: str, batch_id: int) -> None:
        """Take back a batch that nobody approved yet. Later an approver must cancel it on the ledger."""
        batch = self.read(batch_id)
        if batch["state"] != "waiting" or self.store.one("SELECT 1 FROM approvals WHERE batch_id=?", batch_id):
            raise Problem("These payments have an approval. An approver can cancel them.")
        with self.store.change():
            self._close(batch_id, "cancelled")
            self.store.note(who, f"took back payment list {batch_id}")
        self.judging.check_lines(batch["file_id"])
