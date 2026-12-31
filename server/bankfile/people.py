"""Who takes part: opening the account, and replacing approvers. Two agree, a wait, then the new one signs."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .core import Part, Problem, ask_ledger

if TYPE_CHECKING:
    from sqlite3 import Row

    from .batches import Batches
    from .core import Shared
    from .sending import Sending


class People(Part):
    def __init__(self, shared: Shared, sending: Sending, batches: Batches) -> None:
        super().__init__(shared)
        self.sending, self.batches = sending, batches

    def approvers(self) -> list[Row]:
        return [u for u in self.colleagues() if u["address"]]

    def colleagues(self) -> list[Row]:
        """Everybody whose page has its key. An approver has a wallet too."""
        ready = "page IS NOT NULL AND (role<>'approver' OR address IS NOT NULL)"
        return self.store.all(f"SELECT * FROM users WHERE {ready} ORDER BY id")

    def open_account(self, who: str) -> None:
        people = {u["address"] or u["page"]: u["page"] for u in self.colleagues()}
        if len(self.approvers()) < 2:
            raise Problem("Two approvers must first connect their wallet.")
        with self.shared.one_at_a_time:
            ask_ledger(self.ledger.open_account, people, self.company.limit_cents)
        self.store.put("opened", True)
        self.store.note(who, "opened the company account")

    @staticmethod
    def named_in(subject: str) -> dict[str, str]:
        """The addresses in "to remove>to add>page key of who is added". One of the first two may be empty."""
        remove, add, page = subject.split(">")
        return {"remove": remove, "add": add, "page": page}

    def after_change(self, purpose: str, subject: str) -> None:
        change = tuple(self.named_in(subject).values())
        if purpose == "approver_request":
            self.store.run("INSERT OR IGNORE INTO approver_changes VALUES(?,?,?)", *change)
        else:
            self.store.run("DELETE FROM approver_changes WHERE remove=? AND added=? AND page=?", *change)
        for batch in self.store.all("SELECT id FROM batches WHERE state IN ('waiting','approved')"):
            self.batches.read(batch["id"])

    def changes(self) -> list:
        """[(address to remove, address to add, its page key, what the ledger says)] of every change that waits."""
        rows = [tuple(r) for r in self.store.all("SELECT * FROM approver_changes")]
        found = [(*change, ask_ledger(self.ledger.approver_change, *change)) for change in rows]
        return [f for f in found if f[3]]

    def finish_changes(self) -> None:
        """Remove approvers whose waiting time is over."""
        for remove, add, page, change in self.changes():
            if not add and change.ready_at and change.ready_at <= time.time():  # with a new person, that person signs
                self.sending.send_and_wait(prepared=self.ledger.prepare_remove_approver(remove))
                self.after_change("approver_apply", f"{remove}>{add}>{page}")
                self.store.note("server", f"removed {remove} after the waiting time")
