"""Asks for payments that must be refused, for the guided demo."""

import os
import time

from stellar_sdk import Asset, parse_transaction_envelope_from_xdr, scval
from stellar_sdk import xdr as X

from ..ledger import LedgerDown, LedgerRefused
from ..ledger.soroban import SorobanLedger
from ..ledger.testnet import PASSPHRASE

# The lender of contract/client, on the test network.
LENDER = "CAKMIHMQDW7AL33XCWCMI4VWNGTQ2645O45DCOBI7U4BJEEEONKYXWEC"


class DemoLedger(SorobanLedger):
    """The real ledger with the demo's tricks."""

    def try_lend(self, paid):
        """A supplier shows another company's contract the code of a paid bill. That contract asks ours, and refuses."""
        lumens, own = Asset.native().contract_id(PASSPHRASE), self._key("sender").public_key
        company, token, borrower = (scval.to_address(a) for a in (self.address, lumens, own))

        def loan(code):
            return "lend", [company, scval.to_bytes(code), token, borrower, scval.to_int128(1)], None, LENDER

        unpaid = os.urandom(32)
        lent = self._simulate(*loan(unpaid))
        if lent.error or not self._simulate(*loan(paid)).error:
            raise LedgerDown("The lender on the test network did not answer as it should.")
        # A refused call does not say what it reads: the same as the loan on the other code.
        read = X.SorobanTransactionData.from_xdr(lent.transaction_data).to_xdr_bytes().replace(unpaid, paid)
        words = "the lender asked our contract, heard that this bill is paid, and kept its money"
        return LedgerRefused(words), self._send_wrong(
            self._invoke(*loan(paid)), X.SorobanTransactionData.from_xdr_bytes(read)
        )

    def try_pay(self, root, line, batch, sent, changed_cents=None):
        """Ask the contract for a payment it must refuse. `sent` is the transaction that paid this line."""
        envelope = parse_transaction_envelope_from_xdr(sent, PASSPHRASE)
        plain = getattr(envelope.transaction, "inner_transaction_envelope", envelope)  # inside, when the fee was dear
        return self._try("pay", self._pay_arguments(root, [line], batch, changed_cents), plain.transaction.soroban_data)

    def try_let_in(self, payee):
        """The server alone says where a supplier is paid: at its own account."""
        own = scval.to_address(self._key("sender").public_key)
        arguments = [scval.to_bytes(payee), own, scval.to_bytes(bytes(64))]
        seen = self._simulate("payee", [scval.to_bytes(payee)]).transaction_data
        return self._try("link_payee", arguments, X.SorobanTransactionData.from_xdr(seen))

    def _try(self, function, arguments, like):
        error = self._simulate(function, arguments).error
        if not error:
            raise LedgerDown("The contract would accept this call, so it was not sent.")
        return self._refusal(error), self._send_wrong(self._invoke(function, arguments), like)

    def _send_wrong(self, call, like):
        """Sends a call that must fail, so that the refusal is on the ledger. `like` lends the list of ledger entries."""
        like.resources.instructions = X.Uint32(50_000_000)
        like.resource_fee = X.Int64(max(like.resource_fee.int64, 50_000_000))
        prepared = self._sign_plain(self._key("sender"), lambda builder: call(builder).set_soroban_data(like))
        self.send(prepared)
        while (outcome := self.outcome(prepared)) == "unknown":
            time.sleep(1)
        return prepared.tx if outcome == "failed" else ""
