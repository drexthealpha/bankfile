"""Sending one transaction, and the lumens that the network fees cost."""

import time

from .core import Part, Problem, ask_ledger
from .ledger import LedgerDown
from .ledger.testnet import LUMEN, lumens

LOW = 500 * LUMEN  # refill below this
ENOUGH_FOR = 10  # or when it is not enough for this many payments or new suppliers


class Sending(Part):
    def send_and_wait(self, operation=None, prepared=None, what="", wallet=""):
        """`what` and `wallet` say in our records what the network fee was for."""
        with self.shared.one_at_a_time:
            prepared = prepared or ask_ledger(self.ledger.prepare, operation)
            ask_ledger(self.ledger.send, prepared)
            end = time.time() + self.shared.wait_seconds
            while (result := ask_ledger(self.ledger.outcome, prepared)) == "unknown" and time.time() < end:
                time.sleep(1)
        if result != "done":
            raise Problem("The ledger did not confirm this. Look again in a minute before you repeat it.")
        self.note_fee(what or (operation or {}).get("action", ""), prepared.tx, wallet)
        return prepared.tx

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
