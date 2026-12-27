"""Asking the contract for payments it must refuse, so that the guided demo can show the refusals."""

import time

from stellar_sdk import FeeBumpTransactionEnvelope, TransactionBuilder, parse_transaction_envelope_from_xdr, scval
from stellar_sdk import xdr as X

from . import LedgerDown, Prepared
from .testnet import BASE_FEE, PASSPHRASE, SEND_SECONDS


class Cheats:
    def try_pay(self, root, line, batch, sent, changed_cents=None):
        """Ask the contract for a payment it must refuse. `sent` is the transaction that paid this line."""
        envelope = parse_transaction_envelope_from_xdr(sent, PASSPHRASE)
        plain = (
            envelope.transaction.inner_transaction_envelope
            if isinstance(envelope, FeeBumpTransactionEnvelope)
            else envelope
        )
        like = plain.transaction.soroban_data
        return self._try("pay", self._pay_arguments(root, [line], batch, changed_cents), like)

    def try_let_in(self, payee):
        """The server alone says where a supplier is paid: at the server's own account. Nobody has the code for that."""
        own = scval.to_address(self._key("sender").public_key)
        arguments = [scval.to_bytes(payee), own, scval.to_bytes(bytes(64))]
        return self._try("link_payee", arguments, self._simulate("payee", [scval.to_bytes(payee)])[1])

    def _simulate(self, function, arguments):
        """(error text, what the call reads and writes) of a call from the server's own account."""
        builder = TransactionBuilder(
            self._call(self.rpc.load_account, self._key("sender").public_key), PASSPHRASE, BASE_FEE
        )
        self._invoke(function, arguments)(builder)
        answer = self._call(self.rpc.simulate_transaction, builder.set_timeout(SEND_SECONDS).build())
        return answer.error, answer.transaction_data and X.SorobanTransactionData.from_xdr(answer.transaction_data)

    def _try(self, function, arguments, like):
        """Normally a call that would fail is never sent. Here it is sent anyway, so that the refusal is on the ledger.
        `like` lends the list of ledger entries, which the network cannot work out for a call that fails."""
        error, _ = self._simulate(function, arguments)
        if not error:
            raise LedgerDown("The contract would accept this call, so it was not sent.")
        refusal = self._refusal(error)
        sender = self._key("sender")
        like.resources.instructions = X.Uint32(50_000_000)
        like.resource_fee = X.Int64(max(like.resource_fee.int64, 50_000_000))
        builder = TransactionBuilder(self._call(self.rpc.load_account, sender.public_key), PASSPHRASE, BASE_FEE)
        self._invoke(function, arguments)(builder)
        builder.set_soroban_data(like)
        envelope = builder.set_timeout(SEND_SECONDS).build()
        envelope.sign(sender)
        prepared = Prepared(
            envelope.hash_hex(), envelope.to_xdr(), envelope.transaction.preconditions.time_bounds.max_time
        )
        self.send(prepared)
        while (outcome := self.outcome(prepared)) == "unknown":
            time.sleep(1)
        return refusal, prepared.tx if outcome == "failed" else ""
