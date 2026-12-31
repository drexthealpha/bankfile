"""The bank statement and the status report."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from bankfiles import statement

from .core import Part, Problem, ask_ledger
from .store import now

if TYPE_CHECKING:
    from .core import Shared
    from .paying import Paying
    from .receiving import Receiving


class Books(Part):
    def __init__(self, shared: Shared, paying: Paying, receiving: Receiving) -> None:
        super().__init__(shared)
        self.paying, self.receiving = paying, receiving

    def book_balance(self) -> tuple:
        """(balance at the last statement, movements since then)."""
        last = self.store.one("SELECT * FROM statements ORDER BY id DESC LIMIT 1")
        opening = last["closing"] if last else ask_ledger(self.ledger.opening_cents)
        moves = self.store.all(
            "SELECT m.*, l.payment_info_id, l.instruction_id, l.end_to_end_id, l.name, l.account, l.account_is_iban,"
            " l.original_text, l.remittance, l.reference, l.batch_id, l.file_id, f.msg_id"
            " FROM movements m LEFT JOIN lines l ON l.id=m.line_id LEFT JOIN files f ON f.id=l.file_id"
            " WHERE m.statement_id IS NULL ORDER BY m.id"
        )
        return opening, moves

    def make_statement(self, who: str) -> int:
        """Close the period: everything since the last statement. Each movement is on exactly one statement."""
        with self.shared.one_at_a_time:
            self.paying.settle_open_sends()
            if self.store.one("SELECT 1 FROM sends WHERE state='sending'"):
                raise Problem("A payment is still on its way. Try again in a minute.")
            for tries_left in reversed(range(3)):
                self.receiving.read_deposits()
                opening, moves = self.book_balance()
                closing = ask_ledger(self.ledger.balance)
                if statement.closes(opening, moves, closing) or not tries_left:
                    break
                time.sleep(min(5, self.shared.wait_seconds / 2))  # a customer may have paid between the two questions
            if not moves:
                raise Problem("Nothing has moved since the last statement.")
            with self.store.change():
                made_at = now()
                last = self.store.one("SELECT MAX(id) AS id FROM statements")["id"] or 0
                try:
                    xml = statement.bank_statement(
                        last + 1,
                        self.company.account,
                        self.company.currency,
                        opening,
                        closing,
                        moves,
                        made_at,
                        self.ledger.label,
                        self.company.id,
                    )
                except statement.NotBalanced as e:
                    raise Problem(
                        f"No statement was made, because our records and the ledger differ. {e} "
                        "If our records were lost, upload the earlier payment files again."
                    ) from e
                self.store.run("INSERT INTO statements VALUES(?,?,?,?,?)", last + 1, opening, closing, xml, made_at)
                self.store.db.executemany(
                    "UPDATE movements SET statement_id=? WHERE id=?", [(last + 1, m["id"]) for m in moves]
                )
                self.store.note(who, f"made statement {last + 1}")
        return last + 1

    def status_report(self, file_id: int) -> bytes:
        file = self.store.one("SELECT * FROM files WHERE id=?", file_id)
        if not file or not file["version"].startswith("pain.001") or not file["msg_id"]:
            raise Problem("A status report exists only for bank payment files (pain.001).")
        lines = self.store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file_id)
        return statement.status_report(file, lines, now())
