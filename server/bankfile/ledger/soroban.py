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
from stellar_sdk import (Account, Address, Asset, Keypair, Network, SorobanServer, TransactionBuilder, TransactionEnvelope, auth,
                         scval, soroban_rpc)
from stellar_sdk import xdr as X
from stellar_sdk.decorated_signature import DecoratedSignature
from stellar_sdk.exceptions import (AccountNotFoundException, BadSignatureError, PrepareTransactionException, SdkError)

from . import BatchView, Change, Ledger, LedgerDown, LedgerRefused, Paid, Prepared, merkle, signed_digest

RPC = "https://soroban-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org"
PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE
UNITS_PER_CENT = 100_000  # a Stellar asset has 7 decimals
OPENING_CENTS = 1_000_000
BASE_FEE = 10_000
SEND_SECONDS = 60
SIGNATURE_LEDGERS = 8 * 17_280  # about 8 days: a supplier's signature waits for the approver
ERRORS = {
    2: ("NotApprover", "that address is not an approver of this company"),
    3: ("Paused", "payments are paused"),
    6: ("NoReference", "the line has no invoice reference"),
    7: ("AlreadyLinked", "this supplier already has an address"),
    8: ("NotLinked", "this supplier has no linked address"),
    9: ("SamePerson", "a different approver must sign this"),
    10: ("NoChange", "no address change is waiting"),
    11: ("ChangePending", "another address change is already waiting"),
    12: ("TooEarly", "the waiting time is not over"),
    13: ("BadAddress", "this address cannot be used"),
    14: ("BatchNotFound", "this batch is not approved"),
    15: ("BatchExpired", "the approval has expired"),
    16: ("BatchCancelled", "this batch was cancelled"),
    18: ("BatchMismatch", "the approved numbers differ from this batch"),
    19: ("SecondApprovalNeeded", "this batch needs a second approver"),
    20: ("LineNotInBatch", "the line or the supplier's address changed after approval; make a new batch"),
    21: ("AlreadyPaid", "this invoice was already paid"),
    22: ("RepeatNotApproved", "paying this invoice again was not approved by a second person"),
    23: ("BadSequence", "this payment is not the next one for the invoice"),
    24: ("OverBatchTotal", "this is more than was approved"),
    26: ("NotPaused", "payments are not paused"),
    27: ("AlreadyApproved", "two people have already approved this"),
    28: ("TooManyKeys", "the line names more than 20 invoices"),
    29: ("RepeatedKey", "the line names an invoice twice"),
}


class SorobanLedger(Ledger):
    label = "Stellar testnet"

    def __init__(self, folder: Path, wasm: Path, change_wait=300):
        self.file, self.key_file, self.wasm = folder / "stellar.json", folder / "server-keys.json", wasm
        self.change_wait = change_wait
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        self._local = threading.local()
        self._pool = ThreadPoolExecutor(8)
        self._keys = None

    # ---- connection ----

    @property
    def rpc(self):
        if not hasattr(self._local, "rpc"):
            self._local.rpc = SorobanServer(RPC)
        return self._local.rpc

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
        if self._keys is None:
            if not self.key_file.exists():
                keys = {n: Keypair.random().secret for n in ("sender", "test_token_issuer")}
                with os.fdopen(os.open(self.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                    json.dump(keys, f)
            self._keys = {n: Keypair.from_secret(s) for n, s in json.loads(self.key_file.read_text()).items()}
        return self._keys[name]

    def _save(self, **values):
        self.state |= values
        temporary = self.file.with_suffix(".tmp")
        with open(temporary, "w") as f:
            json.dump(self.state, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.file)

    def explorer(self, tx):
        return f"https://stellar.expert/explorer/testnet/tx/{tx}" if re.fullmatch("[0-9a-f]{64}", tx or "") else ""

    # ---- opening the account ----

    def is_open(self):
        return "start_ledger" in self.state

    def opening_cents(self):
        return self.state["opening_cents"]

    def open_account(self, approvers, limit_cents):
        """Deploy the contract and fill it with test money. Each step is saved, so a stopped run can continue."""
        if self.is_open():
            raise LedgerRefused("the account is already open")
        sender, issuer = self._key("sender"), self._key("test_token_issuer")
        for address in (sender.public_key, issuer.public_key, *approvers):
            self._fund(address)  # the ledger checks signatures only for accounts that exist
        asset = Asset("EUR", issuer.public_key)
        token = asset.contract_id(PASSPHRASE)
        if "token" not in self.state:
            self._run(issuer, lambda b: b.append_create_stellar_asset_contract_from_asset_op(asset))
            self._save(token=token, asset=f"EUR:{issuer.public_key}")
        if "wasm_hash" not in self.state:
            result = self._run(sender, lambda b: b.append_upload_contract_wasm_op(self.wasm.read_bytes()))
            self._save(wasm_hash=scval.from_bytes(result).hex())
        if "contract" not in self.state:
            arguments = [scval.to_vec([scval.to_address(a) for a in approvers]), scval.to_address(token),
                         scval.to_int128(limit_cents * UNITS_PER_CENT), scval.to_uint64(self.change_wait)]
            result = self._run(sender, lambda b: b.append_create_contract_op(self.state["wasm_hash"], sender.public_key, arguments))
            self._save(contract=scval.from_address(result).address)
        if not self.balance():
            self._run(issuer, lambda b: b.append_invoke_contract_function_op(token, "transfer", [
                scval.to_address(issuer.public_key), scval.to_address(self.state["contract"]),
                scval.to_int128(OPENING_CENTS * UNITS_PER_CENT)]))
        self._save(opening_cents=self.balance(), start_ledger=self._call(self.rpc.get_latest_ledger).sequence + 1)

    def _fund(self, address):
        """Free test lumens for a new testnet account."""
        try:
            self._call(self.rpc.load_account, address)
        except AccountNotFoundException:
            response = self._call(requests.get, FRIENDBOT, params={"addr": address}, timeout=60)
            if response.status_code != 200:
                raise LedgerDown("The testnet funding service did not answer.") from None

    def _run(self, key, build):
        """Send one set-up transaction and return its result value."""
        prepared = self._sign(key, build)
        self.send(prepared)
        while (outcome := self.outcome(prepared)) == "unknown":
            time.sleep(1)
        if outcome != "done":
            raise LedgerDown("A set-up step was not confirmed. Try again; it continues where it stopped.")
        answer = self._call(self.rpc.get_transaction, prepared.tx)
        return X.TransactionMeta.from_xdr(answer.result_meta_xdr).v4.soroban_meta.return_value

    # ---- building and sending ----

    def _sign(self, key, build):
        source = self._call(self.rpc.load_account, key.public_key)
        builder = TransactionBuilder(source, PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        build(builder)
        envelope = builder.build()
        try:
            envelope = self._call(self.rpc.prepare_transaction, envelope)
        except PrepareTransactionException as e:
            raise self._refusal(e.simulate_transaction_response.error) from None
        envelope.sign(key)
        return Prepared(envelope.hash_hex(), envelope.to_xdr(), envelope.transaction.preconditions.time_bounds.max_time)

    @staticmethod
    def _refusal(error):
        """Translate a simulation error. Only the first code belongs to our contract; later ones are call details."""
        found = re.search(r"HostError: Error\(Contract, #(\d+)\)", error or "")
        name, text = ERRORS.get(int(found[1]) if found else 0, ("", "it did not accept this request"))
        if not name:
            print(f"Ledger error without a known code: {(error or '')[:600]}", flush=True)
        return LedgerRefused(text, name)

    def _invoke(self, function, arguments, entries=None):
        return lambda b: b.append_invoke_contract_function_op(self.state["contract"], function, arguments, entries)

    def send(self, prepared):
        # The answer to a send is not final. `outcome` decides, so an odd answer here is not treated as a failure.
        self._call(self.rpc.send_transaction, prepared.body)

    def outcome(self, prepared):
        answer = self._call(self.rpc.get_transaction, prepared.tx)
        if answer.status == soroban_rpc.GetTransactionStatus.SUCCESS:
            return "done"
        if answer.status == soroban_rpc.GetTransactionStatus.FAILED:
            return "failed"
        return "dead" if answer.latest_ledger_close_time > prepared.valid_until else "unknown"

    # ---- what people sign ----

    def draft(self, action, signers, **args):
        if action == "accept_token":
            return self._draft_trustline(args["address"])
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

    def _leaf(self, line):
        return merkle.leaf(line.keys, line.seq, line.payee, line.cents * UNITS_PER_CENT,
                           scval.to_address(line.address).to_xdr_bytes(), scval.to_address(self.state["token"]).to_xdr_bytes())

    def batch_root(self, lines):
        return merkle.root([self._leaf(line) for line in lines])

    def prepare_pay(self, root, lines, batch):
        leaves = [self._leaf(line) for line in batch]
        arguments = scval.to_vec([scval.to_struct({
            "keys": scval.to_vec([scval.to_bytes(k) for k in line.keys]), "seq": scval.to_uint32(line.seq), "payee_hash": scval.to_bytes(line.payee),
            "amount": scval.to_int128(line.cents * UNITS_PER_CENT),
            "proof": scval.to_vec([scval.to_bytes(p) for p in merkle.proof(leaves, batch.index(line))])}) for line in lines])
        try:
            return self._sign(self._key("sender"), self._invoke("pay", [scval.to_bytes(root), arguments]))
        except LedgerRefused as refusal:
            if len(lines) == 1 and self.needs_token(lines[0].address):
                raise LedgerRefused("the supplier's wallet does not accept this token yet") from None
            if len(lines) == 1 and self.balance() < lines[0].cents:
                raise LedgerRefused("there is not enough money in the account") from None
            raise refusal

    def prepare_apply_change(self, payee):
        return self._sign(self._key("sender"), self._invoke("apply_change", [scval.to_bytes(payee)]))

    # ---- reading ----

    def _view(self, contract, function, *arguments):
        source = Keypair.from_raw_ed25519_public_key(bytes(32)).public_key  # reading needs no account of ours
        builder = TransactionBuilder(Account(source, 0), PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        builder.append_invoke_contract_function_op(contract, function, list(arguments))
        answer = self._call(self.rpc.simulate_transaction, builder.build())
        if answer.error:
            raise self._refusal(answer.error)
        return scval.to_native(X.SCVal.from_xdr(answer.results[0].xdr))

    def _own_view(self, function, *arguments):
        return self._view(self.state["contract"], function, *arguments)

    def paid(self, key):
        record = self._own_view("paid", scval.to_bytes(key))
        return Paid(_cents(record["total"]), record["count"], record["last_seq"], record["joined"])

    def payee(self, payee):
        found = self._own_view("payee", scval.to_bytes(payee))
        return found and found.address

    def paid_many(self, keys):
        keys = list(keys)
        return dict(zip(keys, self._pool.map(self.paid, keys)))

    def payee_many(self, payees):
        payees = list(payees)
        return dict(zip(payees, self._pool.map(self.payee, payees)))

    def batch(self, root):
        b = self._own_view("batch", scval.to_bytes(root))
        if not b:
            return None
        approvers = tuple(a.address for a in (b["first"], b["second"]) if a)
        return BatchView(_cents(b["total"]), b["count"], b["expires"], approvers,
                         not b["cancelled"] and b["expires"] > time.time())

    def change(self, payee):
        c = self._own_view("change", scval.to_bytes(payee))
        return c and Change(c["new"].address, c["by"].address, c["ready_at"])

    def paused(self):
        return self._own_view("config")["paused"]

    def balance(self):
        units = self._view(self.state["token"], "balance", scval.to_address(self.state["contract"]))
        return _cents(units)

    def needs_token(self, address):
        if address.startswith("C"):
            return False  # contracts hold tokens without a trustline
        code, issuer = self.state["asset"].split(":")
        key = X.LedgerKey(X.LedgerEntryType.TRUSTLINE, trust_line=X.LedgerKeyTrustLine(
            Keypair.from_public_key(address).xdr_account_id(), Asset(code, issuer).to_trust_line_asset_xdr_object()))
        return not self._call(self.rpc.get_ledger_entries, [key]).entries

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

    def deposits(self, cursor):
        own = scval.to_address(self.state["contract"])
        topics = [[scval.to_symbol("transfer"), "*", own, "*"], [scval.to_symbol("mint"), own, "*"],
                  [scval.to_symbol("mint"), "*", own, "*"]]
        events, cursor = self._events(self.state["token"], topics, cursor or f"ledger:{self.state['start_ledger']}")
        found = []
        for event in events:
            value = scval.to_native(X.SCVal.from_xdr(event.value))
            units = value["amount"] if isinstance(value, dict) else value
            if _cents(units):
                found.append((event.id, _cents(units), event.transaction_hash))
        return found, cursor


def _cents(units):
    """Whole cents. A stranger can send the contract a part of a cent; a bank statement cannot show that, so drop it."""
    return units // UNITS_PER_CENT
