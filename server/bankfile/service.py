"""The payment core. Each part is in its own file; `Service` puts them together.

Two rules hold everywhere. A line is written down before anything is sent. What was paid is read from the ledger,
never from our own records."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .batches import Batches
from .books import Books
from .core import Company, Problem, Shared
from .files import Files
from .judging import Judging
from .orders import Orders
from .paying import Paying
from .people import People
from .receiving import Receiving
from .releasing import Releasing
from .sending import Sending
from .signing import Requests, Signing
from .suppliers import SupplierPage, Suppliers

if TYPE_CHECKING:
    from .ledger import Ledger
    from .store import Store

__all__ = ["Company", "Problem", "Service"]


class Service:
    def __init__(self, store: Store, ledger: Ledger, company: Company, wait_seconds: int = 60) -> None:
        self.store, self.ledger, self.company = store, ledger, company
        self.shared = shared = Shared(store, ledger, company, wait_seconds)
        self.sending, self.suppliers, self.receiving = Sending(shared), Suppliers(shared), Receiving(shared)
        self.requests = Requests(shared)
        self.judging = Judging(shared, self.suppliers)
        self.files = Files(shared, self.judging)
        self.releasing = Releasing(shared, self.suppliers, self.judging)
        self.batches = Batches(shared, self.judging)
        self.people = People(shared, self.sending, self.batches)
        self.orders = Orders(shared, self.suppliers)
        self.supplier_page = SupplierPage(
            shared, self.suppliers, self.requests, self.sending, self.judging, self.batches
        )
        self.paying = Paying(shared, self.sending, self.batches)
        self.books = Books(shared, self.paying, self.receiving)
        self.signing = Signing(
            *(shared, self.requests, self.sending, self.people, self.suppliers, self.orders),
            *(self.judging, self.releasing, self.batches, self.paying),
        )
        self.send_waiting = lambda: None  # the running server sends by itself what became ready, such as on its day
        self._look_for_lost_records()

    def _look_for_lost_records(self) -> None:
        """An open account that our records know nothing about: they were lost and are being rebuilt from the ledger."""
        if self.ledger.is_open() and not self.store.get("opened"):
            self.store.put("records_lost_at", int(time.time()))
            self.store.put("opened", True)

    def recover(self) -> None:
        """Run at start and then regularly: finish what was open, using the ledger as the truth."""
        if not self.ledger.is_open():
            return
        with self.shared.one_at_a_time:
            self.sending.keep_fee_money()
            self.paying.settle_open_sends()
            try:
                self.receiving.receive()
            except Problem as e:  # money that comes in must not hold up money that goes out
                print(f"Will look for received money again: {e}", flush=True)
            for batch in self.store.all("SELECT id FROM batches WHERE state IN ('waiting','approved') ORDER BY id"):
                self.paying.pay(batch["id"])
            self.paying.lock_parts()
            self.paying.pay_parts()
            self.supplier_page.finish_changes()
            self.people.finish_changes()
        self.judging.check_lines()
        self.send_waiting()
