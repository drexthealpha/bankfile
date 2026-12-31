"""What people sign: drafted here, signed in their browser, and put together here.

An operation is a plain dict, because it waits in the database between those steps."""

from __future__ import annotations

import binascii
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from stellar_sdk import Address, Asset, Keypair, TransactionBuilder, TransactionEnvelope, auth, scval
from stellar_sdk import xdr as X
from stellar_sdk.decorated_signature import DecoratedSignature
from stellar_sdk.exceptions import BadSignatureError

from . import LedgerRefused, Prepared, signed_digest
from .connection import Connection
from .testnet import BASE_FEE, LEDGERS_PER_DAY, PASSPHRASE, UNITS_PER_CENT

if TYPE_CHECKING:
    from . import PayLine

    pass

SIGNATURE_LEDGERS = 8 * LEDGERS_PER_DAY  # a supplier's signature waits for the approver


def optional(address: str) -> Any:
    return scval.to_address(address) if address else scval.to_void()


def person(address: str, page: str) -> Any:
    if not address:
        return scval.to_void()
    return scval.to_struct({"address": scval.to_address(address), "page": scval.to_address(page)})


class Signatures(Connection):
    def draft(self, action: str, signers: list[str], **args: Any) -> dict:
        if action == "accept_token":
            return self._draft_trustline(args["address"])
        if action == "approver_apply":
            list(self._pool.map(self._fund, {args["add"], args["page"]}))  # accounts must exist before they can sign
        function, arguments = self._arguments(action, signers, args)
        answer = self._simulate(function, arguments)
        if answer.error:
            raise self._refusal(answer.error)
        until = answer.latest_ledger + SIGNATURE_LEDGERS
        entries = {}
        for raw in answer.results[0].auth or []:
            entry = X.SorobanAuthorizationEntry.from_xdr(raw)
            credentials = auth._get_address_credentials(entry.credentials)
            credentials.signature_expiration_ledger = X.Uint32(until)
            entries[Address.from_xdr_sc_address(credentials.address).address] = entry.to_xdr()
        if set(entries) != set(signers):
            raise LedgerRefused("the contract asks for other signatures than expected")
        return {
            "action": action,
            "function": function,
            "arguments": [a.to_xdr() for a in arguments],
            "signers": list(signers),
            "entries": entries,
            "signed": [],
            "until": until,
        }

    def _arguments(self, action: str, signers: list[str], a: dict) -> tuple[str, list]:
        who = scval.to_address(signers[-1])
        b32 = scval.to_bytes
        if action == "approve":
            return "approve", [
                b32(a["root"]),
                scval.to_int128(a["total"] * UNITS_PER_CENT),
                scval.to_uint32(a["count"]),
                scval.to_uint64(a["expires"]),
                who,
                scval.to_vec([]),
            ]
        if action == "repeat":
            return "approve_repeat", [
                b32(a["key"]),
                scval.to_uint32(a["seq"]),
                scval.to_int128(a["cents"] * UNITS_PER_CENT),
                b32(a["payee"]),
                who,
            ]
        if action in ("offer", "early"):
            name, what = {"offer": ("offer", []), "early": ("pay_early", [who])}[action]
            return name, [b32(a["root"]), a["line"], scval.to_int128(a["cents"] * UNITS_PER_CENT), *what]
        if action in ("assign", "assign_waiting"):
            much = scval.to_int128(a["cents"] * UNITS_PER_CENT)
            return action, [b32(a["root"]), a["line"], scval.to_address(a["address"]), much]
        if action == "pass_on":
            keys = scval.to_vec([b32(bytes.fromhex(k)) for k in a["keys"]])
            return action, [keys, who, scval.to_address(a["address"]), scval.to_int128(a["cents"] * UNITS_PER_CENT)]
        if action == "allow":
            return "allow_set_aside", [b32(a["payee"]), scval.to_int128(a["cents"] * UNITS_PER_CENT), who]
        if action == "cancel":
            return "cancel", [b32(a["root"]), who]
        if action in ("pause", "resume"):
            return action, [who]
        if action == "link":
            return "link_payee", [b32(a["payee"]), who, b32(a["code"])]
        if action == "vouch":
            return "vouch", [b32(a["payee"]), b32(bytes.fromhex(a["code"])), who]
        if action == "request_change":
            return "request_change", [b32(a["payee"]), scval.to_address(a["new"])]
        if action == "cancel_change":
            return "cancel_change", [b32(a["payee"]), who]
        if action in ("approver_request", "approver_cancel"):
            return {"approver_request": "request_approver_change", "approver_cancel": "cancel_approver_change"}[
                action
            ], [optional(a["remove"]), person(a["add"], a["page"]), who]
        if action == "approver_apply":
            return "apply_approver_change", [optional(a["remove"]), person(a["add"], a["page"])]
        raise ValueError(action)

    def draft_bill(
        self, action: str, signers: list[str], root: bytes, line: PayLine, batch: Sequence[PayLine], **what: Any
    ) -> dict:
        line = self._pay_arguments(root, [line], batch)[1].vec.sc_vec[0]
        return self.draft(action, signers, root=root, line=line, **what)

    def _draft_trustline(self, address: str) -> dict:
        payer = Keypair.random()  # pays the fee: a supplier pays none, and an empty wallet does not warn about it
        self._fund(address)
        asset = Asset(*self.state["asset"].split(":"))
        builder = TransactionBuilder(self._fund(payer.public_key), PASSPHRASE, BASE_FEE)
        envelope = builder.append_change_trust_op(asset, source=address).set_timeout(15 * 60).build()
        envelope.sign(payer)
        return {"action": "accept_token", "signers": [address], "envelope": envelope.to_xdr(), "signed": []}

    def payload(self, operation: dict, signer: str) -> bytes:
        if operation["action"] == "accept_token":
            return TransactionEnvelope.from_xdr(operation["envelope"], PASSPHRASE).signature_base()
        entry = X.SorobanAuthorizationEntry.from_xdr(operation["entries"][signer])
        return auth.build_authorization_preimage(entry, operation["until"], PASSPHRASE).to_xdr_bytes()

    def unsigned_entry(self, operation: dict, signer: str) -> str:
        """The authorization entry in base64, for a wallet that signs it outside the browser."""
        return operation.get("entries", {}).get(signer, "")

    def add_signature(self, operation: dict, signer: str, signature: bytes) -> dict:
        if signer not in operation["signers"]:
            raise LedgerRefused("this signature was not asked from that address")
        if signer.startswith("C"):
            return self._add_contract_signature(operation, signer, signature)
        key = Keypair.from_public_key(signer)
        try:
            key.verify(signed_digest(self.payload(operation, signer)), signature)
        except BadSignatureError:
            raise LedgerRefused("the signature does not match the address") from None
        if operation["action"] == "accept_token":
            envelope = TransactionEnvelope.from_xdr(operation["envelope"], PASSPHRASE)
            envelope.signatures.append(DecoratedSignature(key.signature_hint(), signature))
            return operation | {"envelope": envelope.to_xdr(), "signed": [signer]}
        value = self.plain_signature(key, signature)
        signed = auth.authorize_entry(operation["entries"][signer], lambda _: value, operation["until"], PASSPHRASE)
        return self._with_entry(operation, signer, signed.to_xdr())

    @staticmethod
    def plain_signature(key: Keypair, signature: bytes) -> Any:
        said = scval.to_struct(
            {"public_key": scval.to_bytes(key.raw_public_key()), "signature": scval.to_bytes(signature)}
        )
        return scval.to_vec([said])

    def _add_contract_signature(self, operation: dict, signer: str, raw: bytes) -> dict:
        """A contract wallet returns the whole signed entry in base64. Only the signature may differ from what we asked."""

        def without_signature(text: str) -> Any:
            entry = X.SorobanAuthorizationEntry.from_xdr(text)
            auth._get_address_credentials(entry.credentials).signature = scval.to_void()
            return entry.to_xdr()

        try:
            signed = raw.decode("ascii").strip()
            same = without_signature(signed) == without_signature(operation["entries"][signer])
        except (ValueError, EOFError, binascii.Error, AttributeError, UnicodeDecodeError):
            same = False
        if not same:
            raise LedgerRefused("this is not the request we asked your wallet to sign")
        return self._with_entry(operation, signer, signed)

    @staticmethod
    def _with_entry(operation: dict, signer: str, entry: str) -> dict:
        return operation | {
            "entries": operation["entries"] | {signer: entry},
            "signed": sorted({*operation["signed"], signer}),
        }

    def prepare(
        self, operation: dict, root: bytes = b"", lines: Sequence[PayLine] = (), batch: Sequence[PayLine] = ()
    ) -> Prepared:
        if set(operation["signed"]) != set(operation["signers"]):
            raise LedgerRefused("a signature is still missing")
        if operation["action"] == "accept_token":
            envelope = TransactionEnvelope.from_xdr(operation["envelope"], PASSPHRASE)
            return Prepared(
                envelope.hash_hex(), envelope.to_xdr(), envelope.transaction.preconditions.time_bounds.max_time
            )
        arguments = [X.SCVal.from_xdr(a) for a in operation["arguments"]]
        if lines:
            arguments[-1] = self._pay_arguments(root, lines, batch)[1]
        entries = [X.SorobanAuthorizationEntry.from_xdr(e) for e in operation["entries"].values()]
        return self._sign(self._key("sender"), self._invoke(operation["function"], arguments, entries))
