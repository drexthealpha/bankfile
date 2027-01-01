"""Where customers pay: each invoice has its own address on the contract (W...). The server has no key to that money."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from stellar_sdk import Asset, Keypair, TransactionBuilder, scval
from stellar_sdk import xdr as X

from ..references import unpack
from ..rules import money
from . import Prepared, Received
from .connection import Connection
from .testnet import PASSPHRASE


class Receiver(Connection):
    @property
    def asset(self) -> str:  # type: ignore[override]
        return self.state["asset"]

    def play_customer(self, cents: int, address: str, bills: Sequence[tuple] = ()) -> str:
        """For the demo and tests: a new wallet gets our test euro, or buys Circle's coins, and signs what the page asks."""
        customer, issuer, asset = Keypair.random(), self._key("test_token_issuer"), Asset(*self.asset.split(":"))
        ours, who = asset.issuer == issuer.public_key, customer.public_key

        def fill(b: Any) -> Any:
            b.append_create_account_op(who, "50").append_change_trust_op(asset, source=who)
            if ours:
                return b.append_payment_op(who, asset, money(cents))
            return b.append_path_payment_strict_receive_op(who, Asset.native(), "5000", asset, money(cents), [])

        self._confirmed(self._sign_plain(issuer, fill, customer))
        envelope: Any = TransactionBuilder.from_xdr(self.ask_customer(who, cents, address, bills)[0], PASSPHRASE)
        envelope.sign(customer)
        until = envelope.transaction.preconditions.time_bounds.max_time
        return self._confirmed(Prepared(envelope.hash_hex(), envelope.to_xdr(), until)).tx

    def deposits(self, cursor: str | None) -> tuple:
        own = scval.to_address(self.state["contract"])
        topics = [[scval.to_symbol("transfer"), "*", own, "*"], [scval.to_symbol("mint"), own, "*"]]
        events, cursor = self._events(self.state["token"], topics, cursor or f"ledger:{self.state['start_ledger']}")
        return [_received(e) for e in events], cursor


def _received(event: Any) -> Received:
    value: Any = scval.to_native(X.SCVal.from_xdr(event.value))
    value = value if isinstance(value, dict) else {"amount": value}
    number = value.get("to_muxed_id")
    payer: Any
    kind, payer = (scval.to_native(X.SCVal.from_xdr(topic)) for topic in event.topic[:2])
    return Received(
        event.id,
        value["amount"],
        event.transaction_hash,
        payer.address if kind == "transfer" else "",
        unpack(number) if isinstance(number, int) else "",
        f"{event.ledger_close_at:%Y-%m-%dT%H:%M:%S}",
    )
