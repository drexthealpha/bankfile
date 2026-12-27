"""The payment core. Each part of the work is in its own file; `Service` puts them together.

Two rules hold everywhere. A line is written down before anything is sent. What was paid is read from the ledger,
never from our own records."""

import threading
import time

from .batches import Batches
from .books import Books
from .core import Company, Problem
from .files import Files
from .judging import Judging
from .ledger import LedgerDown, LedgerRefused
from .ledger.testnet import LUMEN, lumens
from .orders import Orders
from .paying import Paying
from .receiving import Receiving
from .releasing import Releasing
from .signing import Signing
from .suppliers import Suppliers
from .wallets import Wallets

LOW = 500 * LUMEN  # refill below this
ENOUGH_FOR = 10  # or when it is not enough for this many payments or new suppliers

__all__ = ["Company", "Problem", "Service"]


class Service(Files, Judging, Releasing, Batches, Signing, Suppliers, Orders, Paying, Receiving, Books):
    def __init__(self, store, ledger, company, wait_seconds=60):
        self.store, self.ledger, self.company = store, ledger, company
        self.wait_seconds = wait_seconds  # how long to wait for the ledger to confirm
        self.wallets = Wallets(self)
        self.send_waiting = lambda: None  # the running server sends by itself what became ready, such as on its day
        self.pay_soon = self.pay  # the running server replaces this with its background worker
        self._look_for_lost_records()
        self.sending = threading.RLock()  # one sender at a time: the sending account has one sequence number

    def approvers(self):
        return [u for u in self.colleagues() if u["address"]]

    def colleagues(self):
        """Everybody whose page has its key. An approver has a wallet too."""
        ready = "page IS NOT NULL AND (role<>'approver' OR address IS NOT NULL)"
        return self.store.all(f"SELECT * FROM users WHERE {ready} ORDER BY id")

    def _look_for_lost_records(self):
        """An open account that our records know nothing about: they were lost and are being rebuilt from the ledger."""
        if self.ledger.is_open() and not self.store.get("opened"):
            self.store.put("records_lost_at", int(time.time()))
            self.store.put("opened", True)

    def open_account(self, who):
        people = {u["address"] or u["page"]: u["page"] for u in self.colleagues()}
        if len(self.approvers()) < 2:
            raise Problem("Two approvers must first connect their wallet.")
        with self.sending:
            self._ledger(self.ledger.open_account, people, self.company.limit_cents)
        self.store.put("opened", True)
        self.store.note(who, "opened the company account")

    @staticmethod
    def _ledger(call, *args, **kwargs):
        """Turn ledger errors into messages for people."""
        try:
            return call(*args, **kwargs)
        except LedgerRefused as e:
            raise Problem(f"The ledger refused: {e}") from e
        except LedgerDown as e:
            raise Problem(f"The ledger cannot be reached now. Nothing was changed. {e}") from e

    def recover(self):
        """Run at start and then regularly: finish what was open, using the ledger as the truth."""
        if not self.ledger.is_open():
            return
        with self.sending:
            self.keep_fee_money()
            self.settle_open_sends()
            try:
                self.receive()
            except Problem as e:  # money that comes in must not hold up money that goes out
                print(f"Will look for received money again: {e}", flush=True)
            for batch in self.store.all("SELECT id FROM batches WHERE state IN ('waiting','approved') ORDER BY id"):
                if self.read_batch(batch["id"])["state"] == "approved":
                    self.pay(batch["id"])
            self.finish_changes()
        self.check_lines()
        self.send_waiting()

    # ---- Network fees ----

    def note_fee(self, what, tx, wallet=""):
        if what and (stroops := self.ledger.charged(tx)):
            self.store.run("INSERT INTO fees VALUES(?,?,?,?,?)", int(time.time()), what, wallet, tx, stroops)

    def fee_report(self):
        """What is left for network fees and what things cost lately, in plain words. {} when there are no fees."""
        left = self.ledger.fee_money()
        if left is None:
            return {}
        payment, supplier = self._price("payment"), sum(self._price(step) for step in ("wallet", "backup", "link"))
        return {
            "left": left,
            "payment": payment,
            "supplier": supplier,
            "low": left < max(LOW, ENOUGH_FOR * max(payment, supplier)),
        }

    def _price(self, what):
        row = self.store.one("SELECT stroops FROM fees WHERE what=? ORDER BY rowid DESC LIMIT 1", what)
        return row["stroops"] if row else 0

    def keep_fee_money(self):
        """Refill the fee account before it is empty. If that fails, payments go on and the first page keeps warning."""
        report = self.fee_report()
        if report.get("low"):
            try:
                self.ledger.refill()
                self.store.note("server", "got more free test lumens for the network fees")
            except LedgerDown as e:
                print(
                    f"WARNING: only {lumens(report['left'])} lumens are left for network fees, and no more came. {e}",
                    flush=True,
                )
