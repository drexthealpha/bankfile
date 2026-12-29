"""Asks for payments that must be refused, for the guided demo."""

import base64
import time

from stellar_sdk import Address, auth, parse_transaction_envelope_from_xdr, scval
from stellar_sdk import xdr as X

from ..ledger import LedgerDown
from ..ledger.soroban import SorobanLedger
from ..ledger.testnet import PASSPHRASE


class DemoLedger(SorobanLedger):
    """The real ledger with the demo's tricks."""

    def _arguments(self, action, signers, a):
        return ("assign", a["words"]) if action == "assign" else super()._arguments(action, signers, a)

    def sign_over(self, root, line, batch, lender):
        """For the supplier to sign."""
        root, lines = self._pay_arguments(root, [line], batch)
        return self.draft("assign", [line.address], words=[root, lines.vec.sc_vec[0], scval.to_address(lender)])

    def try_lend(self, root, line, batch):
        root, lines = self._pay_arguments(root, [line], batch)
        words = [root, lines.vec.sc_vec[0]]
        seen = X.SorobanTransactionData.from_xdr(self._simulate("will_pay", words).transaction_data)
        return self._try("assign", [*words, scval.to_address(self._key("sender").public_key)], seen)

    def try_other_page(self, operation, page, key, signature):
        """An approval with the wallet's own signature and that of a thief's page, `key`, in place of our page's."""
        arguments = [X.SCVal.from_xdr(a) for a in operation["arguments"]]
        seen = self._simulate(operation["function"], arguments)
        read, entries = base64.b64decode(seen.transaction_data), []
        for raw in seen.results[0].auth:
            new = auth._get_address_credentials(X.SorobanAuthorizationEntry.from_xdr(raw).credentials)
            who = Address.from_xdr_sc_address(new.address).address
            entries.append(X.SorobanAuthorizationEntry.from_xdr(operation["entries"][who]))
            signed = auth._get_address_credentials(entries[-1].credentials)
            if who == page:
                signed.signature = self.plain_signature(key, signature)
            # Each signature has a number that is used once. The dry run made new ones, so ours take their place.
            read = read.replace(new.nonce.to_xdr_bytes(), signed.nonce.to_xdr_bytes())
        like = X.SorobanTransactionData.from_xdr_bytes(read)
        return self._send_wrong(self._invoke(operation["function"], arguments, entries), like)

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
        """Sends a call that must fail, so that the ledger shows it. `like` lends the list of ledger entries."""
        like.resources.instructions = X.Uint32(50_000_000)
        like.resource_fee = X.Int64(max(like.resource_fee.int64, 50_000_000))
        prepared = self._sign_plain(self._key("sender"), lambda builder: call(builder).set_soroban_data(like))
        self.send(prepared)
        while (outcome := self.outcome(prepared)) == "unknown":
            time.sleep(1)
        return prepared.tx if outcome == "failed" else ""
