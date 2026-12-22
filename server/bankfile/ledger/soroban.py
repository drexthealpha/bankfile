"""The real ledger: the company's payment contract on Stellar testnet, reached through a public RPC server.

The server owns one key, used to pay network fees and send transactions. That key can approve nothing: approvals are
signed in the approvers' browsers and checked by the contract."""
import binascii
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from stellar_sdk import (Account, Address, Asset, FeeBumpTransaction, FeeBumpTransactionEnvelope, Keypair, SorobanServer,
                         TransactionBuilder, TransactionEnvelope, auth, scval, soroban_rpc)
from stellar_sdk import xdr as X
from stellar_sdk.decorated_signature import DecoratedSignature
from stellar_sdk.exceptions import AccountNotFoundException, BadSignatureError, PrepareTransactionException, SdkError

from . import (ApproverChange, BatchView, Change, Ledger, LedgerDown, LedgerRefused, Paid, Prepared, Receipt, merkle,
               signed_digest)
from .cheats import Cheats
from .errors import ERRORS
from .opening import Opening
from .passkeys import Passkeys
from .receiver import Receiver
from .testnet import BASE_FEE, LEDGERS_PER_DAY, LUMEN, MAX_FEE, PASSPHRASE, RPC, SEND_SECONDS, UNITS_PER_CENT, lumens

RESERVE = 20 * LUMEN  # an account must always keep a little
KEYS = ("sender", "test_token_issuer", "receiver")
SIGNATURE_LEDGERS = 8 * LEDGERS_PER_DAY  # a supplier's signature waits for the approver


class SorobanLedger(Opening, Receiver, Passkeys, Cheats, Ledger):
    label = "Stellar testnet"
    explorer_site = "https://stellar.expert/explorer/testnet"
    network = RPC  # approvers' browsers ask it directly

    def __init__(self, folder: Path, wasm: Path, change_wait=300, window=86_400):
        self.file, self.key_file, self.wasm = folder / "stellar.json", folder / "server-keys.json", wasm
        self.change_wait, self.window = change_wait, window  # seconds; set for good when the account is opened
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        self._local = threading.local()
        self._pool = ThreadPoolExecutor(8)
        self._keys, self._charged, self._opening, self._lock = None, {}, threading.Lock(), threading.Lock()

    # ---- connection ----

    @property
    def rpc(self):
        if not hasattr(self._local, "rpc"):
            self._local.rpc = SorobanServer(RPC)
        return self._local.rpc

    def check(self):
        self._call(self.rpc.get_health)

    def _call(self, function, *args, **kwargs):
        """One RPC call. Any failure to get a clear answer becomes LedgerDown."""
        for attempt in range(3):
            try:
                return function(*args, **kwargs)
            except (AccountNotFoundException, PrepareTransactionException):
                raise
            except (SdkError, requests.RequestException, OSError) as e:
                error = e
                time.sleep(1 + attempt)
        raise LedgerDown(type(error).__name__)

    def _key(self, name):
        """The server's own throwaway testnet keys, made at first use and readable only by this user."""
        with self._lock:
            if self._keys is None:
                keys = json.loads(self.key_file.read_text()) if self.key_file.exists() else {}
                if missing := {n: Keypair.random().secret for n in KEYS if n not in keys}:  # "receiver" came later than the others
                    _write(self.key_file, keys | missing)
                self._keys = {n: Keypair.from_secret(s) for n, s in (keys | missing).items()}
        return self._keys[name]

    def _save(self, **values):
        with self._lock:
            self.state |= values
            _write(self.file, self.state)

    def explorer(self, tx):
        return f"{self.explorer_site}/tx/{tx}" if re.fullmatch("[0-9a-f]{64}", tx or "") else ""

    # ---- building and sending ----

    def _account(self, address):
        """(account to build a transaction with, its stroops)."""
        key = X.LedgerKey(X.LedgerEntryType.ACCOUNT, account=X.LedgerKeyAccount(Keypair.from_public_key(address).xdr_account_id()))
        found = self._call(self.rpc.get_ledger_entries, [key]).entries
        if not found:
            raise AccountNotFoundException(address)
        entry = X.LedgerEntryData.from_xdr(found[0].xdr).account
        return Account(address, entry.seq_num.sequence_number.int64), entry.balance.int64

    def fee_money(self):
        """Stroops left in the account that pays the network fees."""
        return self._account(self._key("sender").public_key)[1]

    def refill(self):
        self.top_up(self._key("sender").public_key, 1)

    def _sign(self, key, build, ours=True, max_fee=None, tell=None):
        """Build, simulate and sign. `ours`: the call goes to our contract, so its error numbers have a meaning here."""
        source, held = self._account(key.public_key)
        builder = TransactionBuilder(source, PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        build(builder)
        try:
            envelope = self._call(self.rpc.prepare_transaction, builder.build())
        except PrepareTransactionException as e:
            raise self._refusal(e.simulate_transaction_response.error, ours) from None
        until, fee = envelope.transaction.preconditions.time_bounds.max_time, envelope.transaction.fee
        if max_fee and fee > max_fee:
            raise LedgerRefused(f"the network fee could be {lumens(fee)} lumens today, which is more than the company pays")
        if tell:
            tell(fee)
        if fee + RESERVE > held:
            self.top_up(key.public_key, fee + RESERVE - held)
        if fee > MAX_FEE:  # storage is dear at the moment; only an outer transaction has room for such a fee
            envelope.transaction.fee = 100
            envelope.sign(key)
            fee += BASE_FEE
            envelope = FeeBumpTransactionEnvelope(FeeBumpTransaction(key, fee, envelope), PASSPHRASE)
        envelope.sign(key)
        return Prepared(envelope.hash_hex(), envelope.to_xdr(), until, fee)

    def _sign_plain(self, key, build, *others):
        """A transaction that calls no contract. `others` are further keys that must sign it."""
        builder = TransactionBuilder(self._account(key.public_key)[0], PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        build(builder)
        envelope = builder.build()
        for signer in (key, *others):
            envelope.sign(signer)
        return Prepared(envelope.hash_hex(), envelope.to_xdr(), envelope.transaction.preconditions.time_bounds.max_time)

    @staticmethod
    def _refusal(error, ours=True):
        """Translate a simulation error. Only the first code belongs to the called contract; later ones are call details."""
        found = re.search(r"HostError: Error\(Contract, #(\d+)\)", error or "")
        code = int(found[1]) if found else 0
        if not ours:
            return LedgerRefused("the network refused it: " + ((error or "").splitlines() or ["no reason given"])[0][:200], "", code)
        name, text = ERRORS.get(code, ("", "it did not accept this request"))
        if not name:
            print(f"Ledger error without a known code: {(error or '')[:600]}", flush=True)
        return LedgerRefused(text, name, code if name else 0)

    def _invoke(self, function, arguments, entries=None):
        return lambda b: b.append_invoke_contract_function_op(self.state["contract"], function, arguments, entries)

    def send(self, prepared):
        # The answer to a send is not final. `outcome` decides, so an odd answer here is not treated as a failure.
        answer = self._call(self.rpc.send_transaction, prepared.body)
        if answer.error_result_xdr and "INSUFFICIENT_BALANCE" in str(X.TransactionResult.from_xdr(answer.error_result_xdr).result.code):
            raise LedgerDown("The account that pays the network fees is out of lumens.")

    def outcome(self, prepared):
        answer = self._call(self.rpc.get_transaction, prepared.tx)
        if answer.result_xdr:
            self._charged[prepared.tx] = X.TransactionResult.from_xdr(answer.result_xdr).fee_charged.int64
        if answer.status == soroban_rpc.GetTransactionStatus.SUCCESS:
            return "done"
        if answer.status == soroban_rpc.GetTransactionStatus.FAILED:
            return "failed"
        return "dead" if answer.latest_ledger_close_time > prepared.valid_until else "unknown"

    def charged(self, tx):
        """The stroops that a finished transaction cost. Told once."""
        return self._charged.pop(tx, 0)

    def receipt(self, tx):
        """What a finished contract call returned, and in which ledger."""
        answer = self._call(self.rpc.get_transaction, tx)
        meta = X.TransactionMeta.from_xdr(answer.result_meta_xdr)
        return Receipt((meta.v4 or meta.v3).soroban_meta.return_value, answer.ledger)

    # ---- what people sign ----

    def draft(self, action, signers, **args):
        if action == "accept_token":
            return self._draft_trustline(args["address"])
        if action == "approver_apply":
            self._fund(args["add"])  # a new approver's account must exist before it can sign
        function, arguments = self._arguments(action, signers, args)
        builder = TransactionBuilder(self._call(self.rpc.load_account, self._key("sender").public_key), PASSPHRASE, BASE_FEE)
        self._invoke(function, arguments)(builder)
        answer = self._call(self.rpc.simulate_transaction, builder.set_timeout(SEND_SECONDS).build())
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
        return {"action": action, "function": function, "arguments": [a.to_xdr() for a in arguments],
                "signers": list(signers), "entries": entries, "signed": [], "until": until}

    def _arguments(self, action, signers, a):
        who = scval.to_address(signers[-1])
        b32 = scval.to_bytes
        if action == "approve":
            return "approve", [b32(a["root"]), scval.to_int128(a["total"] * UNITS_PER_CENT), scval.to_uint32(a["count"]),
                               scval.to_uint64(a["expires"]), who]
        if action == "repeat":
            return "approve_repeat", [b32(a["key"]), scval.to_uint32(a["seq"]), scval.to_int128(a["cents"] * UNITS_PER_CENT),
                                      b32(a["payee"]), who]
        if action == "cancel":
            return "cancel", [b32(a["root"]), who]
        if action in ("pause", "resume"):
            return action, [who]
        if action == "link":
            return "link_payee", [b32(a["payee"]), scval.to_address(a["address"]), who]
        if action == "request_change":
            return "request_change", [b32(a["payee"]), scval.to_address(a["new"]), who]
        if action == "cancel_change":
            return "cancel_change", [b32(a["payee"]), who]
        if action in ("approver_request", "approver_cancel"):
            return {"approver_request": "request_approver_change", "approver_cancel": "cancel_approver_change"}[action], [
                _optional(a["remove"]), _optional(a["add"]), who]
        if action == "approver_apply":
            return "apply_approver_change", [_optional(a["remove"]), _optional(a["add"])]
        raise ValueError(action)

    def _draft_trustline(self, address):
        self._fund(address)
        code, issuer = self.state["asset"].split(":")
        builder = TransactionBuilder(self._call(self.rpc.load_account, address), PASSPHRASE, BASE_FEE)
        envelope = builder.append_change_trust_op(Asset(code, issuer)).set_timeout(15 * 60).build()
        return {"action": "accept_token", "signers": [address], "envelope": envelope.to_xdr(), "signed": []}

    def payload(self, operation, signer):
        if operation["action"] == "accept_token":
            return TransactionEnvelope.from_xdr(operation["envelope"], PASSPHRASE).signature_base()
        entry = X.SorobanAuthorizationEntry.from_xdr(operation["entries"][signer])
        return auth.build_authorization_preimage(entry, operation["until"], PASSPHRASE).to_xdr_bytes()

    def unsigned_entry(self, operation, signer):
        """The authorization entry in base64, for a wallet that signs it outside the browser."""
        return operation.get("entries", {}).get(signer, "")

    def add_signature(self, operation, signer, signature):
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
        value = scval.to_vec([scval.to_map({scval.to_symbol("public_key"): scval.to_bytes(key.raw_public_key()),
                                            scval.to_symbol("signature"): scval.to_bytes(signature)})])
        signed = auth.authorize_entry(operation["entries"][signer], lambda _: value, operation["until"], PASSPHRASE)
        return self._with_entry(operation, signer, signed.to_xdr())

    def _add_contract_signature(self, operation, signer, raw):
        """A contract wallet has its own kind of signature, so it returns the whole signed entry in base64.
        Everything except the signature must be what we asked; the wallet itself is checked by the simulation."""
        def without_signature(text):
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
    def _with_entry(operation, signer, entry):
        return operation | {"entries": operation["entries"] | {signer: entry},
                            "signed": sorted({*operation["signed"], signer})}

    def prepare(self, operation):
        if set(operation["signed"]) != set(operation["signers"]):
            raise LedgerRefused("a signature is still missing")
        if operation["action"] == "accept_token":
            envelope = TransactionEnvelope.from_xdr(operation["envelope"], PASSPHRASE)
            return Prepared(envelope.hash_hex(), envelope.to_xdr(), envelope.transaction.preconditions.time_bounds.max_time)
        arguments = [X.SCVal.from_xdr(a) for a in operation["arguments"]]
        entries = [X.SorobanAuthorizationEntry.from_xdr(e) for e in operation["entries"].values()]
        return self._sign(self._key("sender"), self._invoke(operation["function"], arguments, entries))

    # ---- paying ----

    def batch_root(self, lines):
        return merkle.root([merkle.line_leaf(line, self.state["token"]) for line in lines])

    def _pay_arguments(self, root, lines, batch, changed_cents=None):
        """`changed_cents` asks for another amount than was approved. Only `try_pay` uses it, to show the refusal."""
        leaves = [merkle.line_leaf(line, self.state["token"]) for line in batch]
        return [scval.to_bytes(root), scval.to_vec([scval.to_struct({
            "keys": scval.to_vec([scval.to_bytes(k) for k in line.keys]), "seq": scval.to_uint32(line.seq), "payee_hash": scval.to_bytes(line.payee),
            "amount": scval.to_int128((changed_cents or line.cents) * UNITS_PER_CENT),
            "proof": scval.to_vec([scval.to_bytes(p) for p in merkle.proof(leaves, batch.index(line))])}) for line in lines])]

    def prepare_pay(self, root, lines, batch):
        try:
            return self._sign(self._key("sender"), self._invoke("pay", self._pay_arguments(root, lines, batch)))
        except LedgerRefused as refusal:
            if len(lines) == 1 and self.needs_token(lines[0].address):
                raise LedgerRefused("the supplier's wallet does not accept this token yet") from None
            if len(lines) == 1 and self.holds(self.state["contract"]) < lines[0].cents:
                raise LedgerRefused("there is not enough money in the account") from None
            raise refusal

    def prepare_apply_change(self, payee):
        return self._sign(self._key("sender"), self._invoke("apply_change", [scval.to_bytes(payee)]))

    def prepare_remove_approver(self, remove):
        return self._sign(self._key("sender"), self._invoke("apply_approver_change", [_optional(remove), _optional("")]))

    # ---- reading ----

    def view(self, contract, function, *arguments):
        """The answer of a contract, without sending anything."""
        source = Keypair.from_raw_ed25519_public_key(bytes(32)).public_key  # reading needs no account of ours
        builder = TransactionBuilder(Account(source, 0), PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        builder.append_invoke_contract_function_op(contract, function, list(arguments))
        answer = self._call(self.rpc.simulate_transaction, builder.build())
        if answer.error:
            raise self._refusal(answer.error, contract == self.state["contract"])
        return scval.to_native(X.SCVal.from_xdr(answer.results[0].xdr))

    def _own_view(self, function, *arguments):
        return self.view(self.state["contract"], function, *arguments)

    def paid(self, key):
        record = self._own_view("paid", scval.to_bytes(key))
        return Paid(_cents(record["total"]), record["count"], record["last_seq"], record["joined"])

    def payee(self, payee):
        found = self._own_view("payee", scval.to_bytes(payee))
        return found and found.address

    def linked_by(self, payee):
        found = self._own_view("linked_by", scval.to_bytes(payee))
        return found and found.address

    def for_each(self, ask, items):
        items = list(items)
        return dict(zip(items, self._pool.map(ask, items)))

    def batch(self, root):
        b = self._own_view("batch", scval.to_bytes(root))
        if not b:
            return None
        current = self.approvers()
        approvers = tuple(a.address for a in (b["first"], b["second"]) if a and a.address in current)
        return BatchView(_cents(b["total"]), b["count"], b["expires"], approvers,
                         not b["cancelled"] and b["expires"] > time.time(), b["needs_two"])

    def approvers(self):
        return [a.address for a in self._own_view("config")["approvers"]]

    def approver_change(self, remove, add):
        c = self._own_view("approver_change", _optional(remove), _optional(add))
        return c and ApproverChange(c["by"].address, c["ready_at"])

    def left_for_one(self):
        return _cents(self._own_view("left_for_one"))

    def change(self, payee):
        c = self._own_view("change", scval.to_bytes(payee))
        return c and Change(c["new"].address, c["by"].address, c["ready_at"])

    def paused(self):
        return self._own_view("config")["paused"]

    def balance(self):
        """The contract's money and what customers paid that was not moved to it yet."""
        return _cents(sum(self._units_of(a) for a in (self.state["contract"], self.receiver()) if a))

    def holds(self, address):
        return _cents(self._units_of(address))

    def _units_of(self, address):
        return self.view(self.state["token"], "balance", scval.to_address(address))

    def needs_token(self, address):
        if address.startswith("C"):
            return False  # contracts hold tokens without a trustline
        code, issuer = self.state["asset"].split(":")
        key = X.LedgerKey(X.LedgerEntryType.TRUSTLINE, trust_line=X.LedgerKeyTrustLine(
            Keypair.from_public_key(address).xdr_account_id(), Asset(code, issuer).to_trust_line_asset_xdr_object()))
        return not self._call(self.rpc.get_ledger_entries, [key]).entries

    def latest_ledger(self):
        return self._call(self.rpc.get_latest_ledger).sequence

    # ---- events ----

    def _events(self, contract, topics, cursor):
        """All events from `cursor` ("ledger:N" or an RPC cursor) to now, and the new cursor."""
        filters = [soroban_rpc.EventFilter(event_type=soroban_rpc.EventFilterType.CONTRACT, contract_ids=[contract],
                                           topics=[[t if t == "*" else t.to_xdr() for t in row] for row in topics])]
        found = []
        start = int(cursor[7:]) if cursor.startswith("ledger:") else None
        if start is not None:
            start = max(start, self._call(self.rpc.get_health).oldest_ledger + 10)
        while True:
            page = self._call(self.rpc.get_events, start_ledger=start, cursor=None if start else cursor, filters=filters, limit=1000)
            found += page.events
            start, cursor = None, page.cursor
            if len(page.events) < 1000 and int(cursor.split("-")[0]) >> 32 >= page.latest_ledger - 1:
                return found, cursor

    def find_payment(self, payee, key, seq):
        events, _ = self._events(self.state["contract"], [[scval.to_symbol("payment"), scval.to_bytes(payee)]],
                                 f"ledger:{self.state['start_ledger']}")
        for event in events:
            value = scval.to_native(X.SCVal.from_xdr(event.value))
            if value["seq"] == seq and key in value["keys"]:
                return event.transaction_hash
        return ""


def _write(path, values):
    """Replace a file as a whole, readable only by this user."""
    temporary = path.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(values, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


def _optional(address):
    return scval.to_address(address) if address else scval.to_void()


def _cents(units):
    """Whole cents. A stranger can send the contract a part of a cent; a bank statement cannot show that, so drop it."""
    return units // UNITS_PER_CENT
