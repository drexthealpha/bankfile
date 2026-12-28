"""Money that comes in: customers pay invoices from ordinary wallets."""

import re

from . import rules
from .core import Part, Problem, ask_ledger
from .ledger.merkle import UNITS_PER_CENT
from .store import now

MEMO_BYTES = 28  # the longest text a Stellar payment can carry


class Receiving(Part):
    def receive(self):
        """Note customers' payments, then move the money from the receiving account to the contract."""
        with self.shared.one_at_a_time:
            if not self.ledger.receiver():
                ask_ledger(self.ledger.open_receiver)
            self.read_deposits()
            if tx := ask_ledger(self.ledger.sweep):
                self.store.note("server", f"moved received money to the contract ({tx[:12]})")

    def read_deposits(self):
        """Write down the money that came in since we last looked."""
        found, cursor = ask_ledger(self.ledger.deposits, self.store.get("deposit_cursor"))
        with self.store.change():
            parts = self.store.get("parts_of_a_cent", 0)
            for r in found:
                cents, rest = divmod(r.units, UNITS_PER_CENT)
                if cents:
                    self._record_received(r.event, cents, r.tx, r.at, r.payer, rules.one_line(r.memo))
                parts += rest
                if parts >= UNITS_PER_CENT:  # a statement has whole cents, but the parts add up in the ledger's balance
                    self._record_received(
                        r.event + ":parts", parts // UNITS_PER_CENT, r.tx, r.at, "", "Parts of a cent added up"
                    )
                    parts %= UNITS_PER_CENT
            self.store.put("parts_of_a_cent", parts)
            self.store.put("deposit_cursor", cursor)

    def _record_received(self, event, cents, tx, at, payer, memo):
        self.store.run(
            "INSERT OR IGNORE INTO movements(kind, cents, tx, event, at, payer, memo) VALUES('deposit',?,?,?,?,?,?)",
            cents,
            tx,
            event,
            at or now(),
            payer,
            memo,
        )

    @staticmethod
    def payment_request(reference, amount_text):
        """What a customer's wallet needs to pay an invoice: (reference as it must be written, cents)."""
        plain, cents = rules.one_line(reference, 200), rules.to_cents(amount_text)
        reference = rules.creditor_reference(plain) or plain
        if not reference:
            raise Problem("Type the payment reference that is printed on the invoice.")
        if re.match(r"RF ?[0-9]{2}", plain.upper()) and not rules.creditor_reference(plain):
            raise Problem(
                "There is a typing mistake in the reference: its check digits do not fit. Copy it from the invoice again."
            )
        if len(reference.encode()) > MEMO_BYTES:
            raise Problem(
                f"This reference is too long for a Stellar payment, which carries {MEMO_BYTES} letters and digits."
            )
        if not cents:
            raise Problem("Type the amount as a plain number with at most two decimals, such as 1250.00.")
        return reference, cents
