"""Where customers pay: each invoice has its own address on the contract (W...). The server has no key to that money."""

from stellar_sdk import Asset, Keypair, scval
from stellar_sdk import xdr as X

from ..references import unpack
from ..rules import money
from . import Received
from .testnet import UNITS_PER_CENT


class Receiver:
    @property
    def asset(self):
        return self.state["asset"]

    def play_customer(self, cents, address):
        """For the demo and tests: a new wallet gets test money and pays like any wallet that was given the address.
        We make our own test euro. Circle's coins are bought with free test lumens on the network's exchange."""
        customer, issuer, asset = Keypair.random(), self._key("test_token_issuer"), Asset(*self.asset.split(":"))
        self._confirmed(
            self._sign_plain(
                issuer,
                lambda b: (
                    b.append_create_account_op(customer.public_key, "5")
                    .append_change_trust_op(asset, source=customer.public_key)
                    .append_payment_op(customer.public_key, asset, money(cents))
                    if asset.issuer == issuer.public_key
                    else b.append_create_account_op(customer.public_key, "5")
                    .append_change_trust_op(asset, source=customer.public_key)
                    .append_path_payment_strict_receive_op(
                        customer.public_key, Asset.native(), "5000", asset, money(cents), []
                    )
                ),
                customer,
            )
        )
        to = [scval.to_address(customer.public_key), scval.to_address(address), scval.to_int128(cents * UNITS_PER_CENT)]
        return self._confirmed(
            self._sign(
                customer,
                lambda b: b.append_invoke_contract_function_op(self.state["token"], "transfer", to),
                ours=False,
            )
        ).tx

    def deposits(self, cursor):
        own = scval.to_address(self.state["contract"])
        topics = [[scval.to_symbol("transfer"), "*", own, "*"], [scval.to_symbol("mint"), own, "*"]]
        events, cursor = self._events(self.state["token"], topics, cursor or f"ledger:{self.state['start_ledger']}")
        return [_received(e) for e in events], cursor


def _received(event):
    value = scval.to_native(X.SCVal.from_xdr(event.value))
    value = value if isinstance(value, dict) else {"amount": value}
    number = value.get("to_muxed_id")
    kind, payer = (scval.to_native(X.SCVal.from_xdr(topic)) for topic in event.topic[:2])
    return Received(
        event.id,
        value["amount"],
        event.transaction_hash,
        payer.address if kind == "transfer" else "",
        unpack(number) if isinstance(number, int) else "",
        f"{event.ledger_close_at:%Y-%m-%dT%H:%M:%S}",
    )
