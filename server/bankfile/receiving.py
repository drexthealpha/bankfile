"""Money that comes in: customers pay invoices from ordinary wallets."""

from __future__ import annotations

import re

from stellar_sdk import StrKey

from . import references, rules
from .core import Part, Problem, ask_ledger
from .ledger.merkle import UNITS_PER_CENT
from .store import now


class Receiving(Part):
    def receive(self) -> None:
        with self.shared.one_at_a_time:
            self.read_deposits()

    def read_deposits(self) -> None:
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

    def _record_received(self, event: str, cents: int, tx: str, at: str, payer: str, memo: str) -> None:
        self.store.run(
            "INSERT OR IGNORE INTO movements(kind, cents, tx, event, at, payer, memo) VALUES('deposit',?,?,?,?,?,?)",
            cents,
            tx,
            event,
            at or now(),
            payer,
            memo,
        )

    def payment_request(self, reference: str, amount_text: str) -> tuple[str, int, str]:
        """What a customer's wallet needs to pay an invoice: (reference, cents, the invoice's own address)."""
        plain, cents = rules.one_line(reference, 200), rules.to_cents(amount_text)
        reference = rules.creditor_reference(plain) or plain.upper()
        if not reference:
            raise Problem("Type the payment reference that is printed on the invoice.")
        if re.match(r"RF ?[0-9]{2}", plain.upper()) and not rules.creditor_reference(plain):
            raise Problem(
                "There is a typing mistake in the reference: its check digits do not fit. Copy it from the invoice again."
            )
        number = references.pack(reference)
        if number is None:
            raise Problem(
                "This reference does not fit in an address, which holds INV/2026/000001, 12 letters, digits, - and /, or 18 digits without RF."
            )
        if not cents:
            raise Problem("Type the amount as a plain number with at most two decimals, such as 1250.00.")
        contract = StrKey.decode_contract(self.ledger.address)
        return reference, cents, StrKey.encode_muxed_contract(contract + number.to_bytes(8))
