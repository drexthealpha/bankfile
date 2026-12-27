"""The receiving account: where customers pay.

An ordinary wallet can write an invoice number (memo) only on a payment to an ordinary account. The network allows no
memo on a payment to a contract. So customers pay this small account, and the server moves the money to the contract.
The server's key can move what is here, which is why it stays only for a moment."""

from stellar_sdk import Asset, Keypair, scval
from stellar_sdk import xdr as X

from ..rules import money
from . import Received
from .testnet import UNITS_PER_CENT

SWEEP_UNITS = 100 * UNITS_PER_CENT  # moving money costs a network fee, so less than 1.00 waits


class Receiver:
    @property
    def asset(self):
        return self.state["asset"]

    def receiver(self):
        return self.state.get("receiver", "")

    def open_receiver(self):
        """It accepts only the company's token, so other tokens bounce at the network by themselves."""
        key = self._key("receiver")
        self._fund(key.public_key)
        own = self.own_asset()
        self._run(
            key,
            lambda b: b.append_change_trust_op(own).append_manage_data_op("config.memo_required", "1"),  # SEP-29
            result=False,
            contract=False,
        )
        self._save(receiver=key.public_key)

    def sweep(self):
        """Everything here goes to the contract. If this is sent twice, the second finds nothing to move."""
        units = self._units_of(self.receiver())
        if units < SWEEP_UNITS:
            return ""
        key = self._key("receiver")
        return self._confirmed(
            self._sign(
                key,
                lambda b: b.append_invoke_contract_function_op(
                    self.state["token"],
                    "transfer",
                    [
                        scval.to_address(key.public_key),
                        scval.to_address(self.state["contract"]),
                        scval.to_int128(units),
                    ],
                ),
                ours=False,
            )
        ).tx

    def play_customer(self, cents, memo):
        """For the demo and tests: a new wallet gets test money and pays like any wallet that opened our payment link.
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
        return self._confirmed(
            self._sign_plain(
                customer, lambda b: b.append_payment_op(self.receiver(), asset, money(cents)).add_text_memo(memo)
            )
        ).tx

    def deposits(self, cursor):
        """Money for the contract or the receiving account. Moving it from the one to the other is not income."""
        own = [scval.to_address(a) for a in (self.state["contract"], self.receiver()) if a]
        topics = [
            row for a in own for row in ([scval.to_symbol("transfer"), "*", a, "*"], [scval.to_symbol("mint"), a, "*"])
        ]
        events, cursor = self._events(self.state["token"], topics, cursor or f"ledger:{self.state['start_ledger']}")
        found = [_received(e) for e in events]
        return [r for r in found if not r.payer or r.payer != self.receiver()], cursor


def _received(event):
    value = scval.to_native(X.SCVal.from_xdr(event.value))
    value = value if isinstance(value, dict) else {"amount": value}
    kind, payer = (scval.to_native(X.SCVal.from_xdr(topic)) for topic in event.topic[:2])
    return Received(
        event.id,
        value["amount"],
        event.transaction_hash,
        payer.address if kind == "transfer" else "",
        _memo(value.get("to_muxed_id")),
        f"{event.ledger_close_at:%Y-%m-%dT%H:%M:%S}",
    )


def _memo(value):
    """The payer's note. The network reports a text memo, a number (memo or M... address), or 32 bytes that name no invoice."""
    if isinstance(value, bytes) and len(value) <= 28:
        value = value.decode("utf-8", "replace")
    return str(value) if isinstance(value, (str, int)) else ""
