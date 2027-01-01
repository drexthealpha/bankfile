"""Paying approved batches. A line is written down before anything is sent, and only the ledger says what was paid."""

from __future__ import annotations

import json
import os
import time
from typing import TYPE_CHECKING

from .core import Part, Problem, ask_ledger
from .ledger import LedgerDown, LedgerRefused, Prepared
from .store import record_paid, record_part

if TYPE_CHECKING:
    from sqlite3 import Row

    from .batches import Batches
    from .core import Shared
    from .ledger import Aside, Paid, PayLine
    from .sending import Sending

LINES_PER_PAYMENT = 25  # measured on testnet: 30 lines fit with one invoice each, 28 with two, 9 with twenty
KEYS_PER_PAYMENT = 60
MOST_TO_FOLLOW = 8  # bills of the next company, in one payment with ours
WAITS = "There is not enough money for it yet. It is paid as soon as a customer pays, in the customer's own payment."
# Errors that concern the whole batch, not one line. Trying the lines one by one would not help.
BATCH_ERRORS = {
    "Paused",
    "BatchNotFound",
    "BatchExpired",
    "BatchCancelled",
    "SecondApprovalNeeded",
    "OnlyLinkerApproved",
}


class Paying(Part):
    def __init__(self, shared: Shared, sending: Sending, batches: Batches) -> None:
        super().__init__(shared)
        self.sending, self.batches = sending, batches
        self.short: set[int] = set()  # lines that there was no money for in this round

    def with_customer(self, cents: int) -> list[tuple]:
        """The approved bills that a customer's payment of `cents` can pay in the same transaction, the oldest first. Each
        as `prepare_pay` takes it."""
        left, room, found = cents + self.batches.free(), LINES_PER_PAYMENT, []
        for batch in self.store.all("SELECT * FROM batches WHERE state='approved' ORDER BY id"):
            frozen = self.batches.lines(batch["id"])
            lines = [frozen[i] for i in self.next_lines(batch["id"])]
            total = sum(line.cents for line in lines)
            if lines and total <= left and len(lines) <= room:
                left, room = left - total, room - len(lines)
                found.append((bytes.fromhex(batch["root"]), lines, list(frozen.values())))
        return found

    def pay(self, batch_id: int) -> None:
        """Pay every line of an approved batch. May be called again at any time; it continues where it stopped."""
        with self.shared.one_at_a_time:
            self.settle_open_sends()
            batch = self.batches.read(batch_id)
            only = None if batch["state"] == "approved" else self.batches.promised(batch_id)
            if only == []:
                return
            self.store.run("UPDATE batches SET problem=NULL WHERE id=?", batch_id)
            self.short.clear()
            frozen = self.batches.lines(batch_id)
            try:
                while waiting := [i for i in self.next_lines(batch_id, only) if i not in self.short]:
                    self._pay_lines(batch, waiting, frozen)
                    if self.store.one("SELECT 1 FROM sends WHERE state='sending'"):
                        break  # no final answer yet; the next round asks again
            except LedgerDown as e:
                self.store.run(
                    "UPDATE batches SET problem=? WHERE id=?",
                    f"The ledger did not take it: {e} The server will try again by itself.",
                    batch_id,
                )
            except LedgerRefused as e:
                self.store.run("UPDATE batches SET problem=? WHERE id=?", f"The ledger refused: {e}", batch_id)
            if self.short:
                self.store.run("UPDATE batches SET problem=? WHERE id=?", WAITS, batch_id)
            self._finish_batch(batch_id)

    def _by_now(self) -> str:
        """Bills up to this second are paid now: a little after their hour, because the ledger's clock may be behind."""
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 30 * (not self.ledger.practice)))

    def next_lines(self, batch_id: int, only: list[int] | None = None) -> list:
        """The next lines to send together, of `only` when given. Each transaction that the ledger could not carry out halves the number."""
        failed = self.store.one("SELECT COUNT(*) AS n FROM sends WHERE batch_id=? AND state='failed'", batch_id)["n"]
        rows = self.store.all(
            "SELECT id, keys FROM lines WHERE batch_id=? AND state='batched' AND COALESCE(date,'')<=?"
            " AND (? OR id IN (SELECT value FROM json_each(?)))"
            " ORDER BY number, part LIMIT ?",
            batch_id,
            self._by_now(),
            only is None,
            json.dumps(only or []),
            max(1, LINES_PER_PAYMENT >> failed),
        )
        chosen, keys, parts = [], 0, 0
        for row in rows:
            keys += len(json.loads(row["keys"]))
            parts += 2 * sum(
                not part["tx"] for part in self.batches.passed_on(row["id"])
            )  # each is a transfer more, counted as two lines
            if chosen and (keys > KEYS_PER_PAYMENT or len(chosen) + parts >= LINES_PER_PAYMENT):
                break
            chosen.append(row["id"])
        return chosen

    def to_follow(self, batch_id: int) -> dict:
        """What a customer's BankFile needs to pay our suppliers in the same transaction as us: our approved bills that
        are not paid yet. They must fit in one payment beside the customer's own."""
        batch = self.batches.read(batch_id)
        ids = [
            row["id"]
            for row in self.store.all(
                "SELECT id FROM lines WHERE batch_id=? AND state='batched' ORDER BY number, part", batch_id
            )
        ]
        if batch["state"] != "approved" or not ids:
            raise Problem("Only approved bills that are not paid yet can go along.")
        if len(ids) > MOST_TO_FOLLOW:
            raise Problem(f"At most {MOST_TO_FOLLOW} bills can go along. Upload those in a file of their own.")
        if any(self.batches.passed_on(line_id) for line_id in ids):
            raise Problem("A supplier has paid others with one of these bills already, so they are paid by themselves.")
        frozen = self.batches.lines(batch_id)
        lines = [frozen[line_id] for line_id in ids]
        told = ask_ledger(self.ledger.to_follow, bytes.fromhex(batch["root"]), lines, list(frozen.values()))
        return {
            "batch": batch["root"],
            "lines": told,
            "due": max(line.due for line in lines),
            "cents": sum(line.cents for line in lines),
        }

    def _pay_lines(self, batch: Row, line_ids: list[int], frozen: dict[int, PayLine]) -> None:
        lines = [frozen[i] for i in line_ids]
        try:
            prepared = self.ledger.prepare_pay(bytes.fromhex(batch["root"]), lines, list(frozen.values()))
        except LedgerRefused as e:
            if e.name in BATCH_ERRORS:
                raise
            if len(line_ids) > 1:  # find the bad line, so the others are still paid
                for line_id in line_ids:
                    self._pay_lines(batch, [line_id], frozen)
            elif self._is_paid(lines[0], self.ledger.paid_many(lines[0].keys)):
                self._record_line(line_ids[0], self.ledger.find_payment(lines[0].payee, lines[0].keys[0], lines[0].seq))
            elif e.name == "NotCovered":
                self.short.add(line_ids[0])
            else:
                self.store.run(
                    "UPDATE lines SET state='held', hold='ledger', code='NARR', reason=? WHERE id=?",
                    f"The ledger refused this line: {e}",
                    line_ids[0],
                )
            return
        self._send_lines(batch, prepared, line_ids)

    def send_approval(self, operation: dict, batch_id: int) -> str:
        """Send an approval. The one that completes a batch pays its first lines in the same step, so nobody waits for a
        second transaction. If the ledger would refuse a line, the approval goes alone and `pay` finds the line."""
        with self.shared.one_at_a_time:
            self.settle_open_sends()
            batch = self.batches.read(batch_id)
            given = self.store.one("SELECT COUNT(*) AS n FROM approvals WHERE batch_id=?", batch_id)["n"]
            line_ids = self.next_lines(batch_id) if given + 1 >= batch["approvals_needed"] else []
            if line_ids:
                frozen = self.batches.lines(batch_id)
                lines = [frozen[i] for i in line_ids]
                try:
                    prepared = self.ledger.prepare(
                        operation, bytes.fromhex(batch["root"]), lines, list(frozen.values())
                    )
                except LedgerRefused:
                    return self.sending.send_and_wait(operation)
                try:
                    self._send_lines(batch, prepared, line_ids)
                    outcome = self.ledger.outcome(prepared)
                except LedgerDown:
                    outcome = "unknown"  # it is written down, so the next round finds out
                if outcome == "failed":  # nothing of it counted, so the approval can go alone and `pay` finds out why
                    return self.sending.send_and_wait(operation)
                if outcome != "done":
                    raise Problem("The ledger did not confirm this. Look again in a minute before you repeat it.")
                return prepared.tx
            return self.sending.send_and_wait(operation)

    def lock_parts(self) -> list:
        """Set the money aside for the parts of bills that wait for it, as soon as a customer paid enough. The bills with
        the first day come first. Returns the transactions."""
        done = []
        rows = self.store.all(
            "SELECT l.*, b.root FROM settings s JOIN lines l ON s.name='passed on ' || l.id JOIN batches b ON b.id=l.batch_id"
            " WHERE l.state='batched' AND b.state='approved' ORDER BY l.date, l.id"
        )
        for line in rows:
            if all(part["tx"] or part["locked"] for part in self.batches.passed_on(line["id"])):
                continue
            frozen = self.batches.lines(line["batch_id"])
            call = bytes.fromhex(line["root"]), frozen[line["id"]], list(frozen.values())
            try:
                tx = self.sending.send_and_wait(prepared=self.ledger.prepare_lock(*call), what="payment")
            except (LedgerRefused, LedgerDown, Problem):
                continue  # not enough money yet
            self.batches.read_parts(line["id"])
            self.store.note("server", f"locked the money for the parts of {line['reference']}, transaction {tx[:12]}")
            done.append(tx)
        return done

    def pay_parts(self) -> None:
        """Pay each part of a bill whose day has come and that is not paid as a whole, one by one: also when there is no
        money for the rest, or when a pause lasts. What the ledger refuses is asked again in the next round."""
        for row in self.store.all("SELECT * FROM settings WHERE name LIKE 'passed on %'"):
            if all(part["tx"] for part in json.loads(row["value"])):
                continue
            line, aside = self.batches.read_parts(int(row["name"].split()[-1]))
            due = (line["date"] or "") <= self._by_now()
            if due and line["state"] == "batched":
                # Its hour came after this round paid whole bills. One payment for all, and not one for each part.
                self.pay(line["batch_id"])
                line, aside = self.batches.read_parts(line["id"])
            if aside.locked and line["state"] != "sending" and due:
                self._record_parts(line, aside)  # what somebody else asked the contract to pay
                for to in aside.parts:
                    self._pay_part(line, to)

    def _record_parts(self, line: Row, aside: Aside, tx: str = "") -> None:
        whole = line["cents"] - sum(aside.parts.values())
        record_part(self.store, line, whole if line["state"] == "paid" else aside.sent, tx)

    def _pay_part(self, line: Row, to: str) -> None:
        keys = [bytes.fromhex(key) for key in json.loads(line["keys"])]
        try:
            tx = self.sending.send_and_wait(prepared=self.ledger.prepare_pay_part(keys, to), what="payment")
        except (LedgerRefused, LedgerDown, Problem):
            return
        self._record_parts(*self.batches.read_parts(line["id"], tx), tx)
        self.store.note("server", f"paid {to} its part of {line['reference']}, transaction {tx[:12]}")

    def _send_lines(self, batch: Row, prepared: Prepared, line_ids: list[int]) -> None:
        with self.store.change() as db:  # written before sending: after a crash we know what to look for
            send_id = db.execute(
                "INSERT INTO sends(batch_id, tx, body, valid_until, line_ids, state) VALUES(?,?,?,?,?,'sending')",
                (batch["id"], prepared.tx, prepared.body, prepared.valid_until, json.dumps(line_ids)),
            ).lastrowid
            db.executemany("UPDATE lines SET state='sending' WHERE id=?", [(i,) for i in line_ids])
        self.ledger.send(prepared)
        _test_pause()
        self._settle(self.store.one("SELECT * FROM sends WHERE id=?", send_id))

    def settle_open_sends(self) -> None:
        """After a crash or lost network: ask the ledger what became of everything we had sent."""
        for send in self.store.all("SELECT * FROM sends WHERE state='sending' ORDER BY id"):
            self._settle(send)

    def _settle(self, send: Row) -> None:
        """Wait for a final answer about one sent transaction, then record what the ledger says about each line."""
        prepared = Prepared(send["tx"], send["body"], send["valid_until"])
        end = time.time() + self.shared.wait_seconds
        while (result := self.ledger.outcome(prepared)) == "unknown":
            if time.time() > end:
                return  # still open; the next round asks again
            self.ledger.send(prepared)  # the same signed transaction can only ever count once
            time.sleep(1)
        self.sending.note_fee("payment", send["tx"])
        frozen = self.batches.lines(send["batch_id"])
        line_ids = json.loads(send["line_ids"])
        paid = self.ledger.paid_many({k for i in line_ids for k in frozen[i].keys})
        with self.store.change():
            for line_id in line_ids:
                if self._is_paid(frozen[line_id], paid):
                    self._record_line(line_id, send["tx"], paid[frozen[line_id].keys[0]])
                elif result == "failed" and len(line_ids) == 1:
                    self.store.run(
                        "UPDATE lines SET state='held', hold='ledger', code='NARR', reason=? WHERE id=?",
                        "The ledger could not carry out this payment.",
                        line_id,
                    )
                else:
                    self.store.run("UPDATE lines SET state='batched' WHERE id=? AND state='sending'", line_id)
            self.store.run(
                "UPDATE sends SET state=? WHERE id=?",
                {"done": "done", "failed": "failed"}.get(result, "lost"),
                send["id"],
            )

    def _record_line(self, line_id: int, tx: str, paid: Paid | None = None) -> None:
        kept = 0
        if self.batches.passed_on(line_id):
            kept = sum(self.batches.read_parts(line_id, tx)[1].parts.values())
        record_paid(self.store, line_id, tx, paid, kept)

    @staticmethod
    def _is_paid(line: PayLine, paid: dict) -> bool:
        """The ledger's word: every key of the line carries this line's payment."""
        return all(paid[k].covers(line) for k in line.keys)

    def _finish_batch(self, batch_id: int) -> None:
        if not self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND state IN ('batched','sending')", batch_id):
            self.store.run("UPDATE batches SET state='done' WHERE id=? AND state='approved'", batch_id)
            self.store.run("UPDATE lines SET batch_id=NULL WHERE batch_id=? AND state='held'", batch_id)


def _test_pause() -> None:
    """Only for the crash test: stop between sending and recording, so the test can kill the server there."""
    seconds = os.environ.get("BANKFILE_TEST_PAUSE_AFTER_SEND")
    if seconds:
        print("TEST: sent, not yet recorded", flush=True)
        time.sleep(float(seconds))
