"""The real ledger: the company's payment contract on Stellar testnet, reached through a public RPC server.

The server's one key pays network fees and sends transactions. It can approve nothing."""

from __future__ import annotations

import binascii
import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stellar_sdk import (
    Account,
    Address,
    Asset,
    FeeBumpTransaction,
    FeeBumpTransactionEnvelope,
    Keypair,
    SorobanServer,
    TransactionBuilder,
    scval,
    soroban_rpc,
)
from stellar_sdk import xdr as X
from stellar_sdk.exceptions import AccountNotFoundException, PrepareTransactionException, SdkError

from . import (
    ApproverChange,
    Aside,
    BatchView,
    Change,
    LedgerDown,
    LedgerRefused,
    Paid,
    Prepared,
    Receipt,
    Vouch,
    merkle,
)
from .errors import ERRORS
from .opening import OPENING_CENTS, Opening
from .receiver import Receiver
from .signatures import Signatures, optional, person
from .testnet import (
    BANK_SERVICE,
    BASE_FEE,
    CIRCLE,
    LUMEN,
    MAX_FEE,
    PASSPHRASE,
    RELAY,
    RPC,
    SEND_SECONDS,
    UNITS_PER_CENT,
)

if TYPE_CHECKING:
    from . import PayLine

CUSTOMER_SECONDS = 300  # a person reads what the wallet shows before signing
RESERVE = 20 * LUMEN  # an account must always keep a little
KEYS = ("sender", "test_token_issuer")


class SorobanLedger(Signatures, Opening, Receiver):
    label = "Stellar testnet"
    explorer_site = "https://stellar.expert/explorer/testnet"
    network = RPC  # approvers' browsers ask it directly

    def __init__(
        self,
        folder: Path,
        wasm: Path,
        change_wait: int = 300,
        window: int = 86_400,
        asset: str = "",
        opening: int = OPENING_CENTS,
    ) -> None:
        self.file, self.key_file, self.wasm = folder / "stellar.json", folder / "server-keys.json", wasm
        self.change_wait, self.window = change_wait, window  # seconds; set for good when the account is opened
        self.wanted = (
            asset  # "USDC", "EURC", or "" and "USD" for a test euro or dollar of our own; also set for good then
        )
        self.opening = opening  # cents that a new account gets of our own test money
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        self._local = threading.local()
        self._pool = ThreadPoolExecutor(8)
        self._opening, self._lock = threading.Lock(), threading.Lock()
        self._keys: dict[str, Keypair] | None = None
        self._charged: dict[str, int] = {}

    @property
    def address(self) -> str:  # type: ignore[override]
        return self.state.get("contract", "")

    # ---- connection ----

    @property
    def rpc(self) -> Any:  # type: ignore[override]
        if not hasattr(self._local, "rpc"):
            self._local.rpc = SorobanServer(RPC)
        return self._local.rpc

    def check(self) -> None:
        self._call(self.rpc.get_health)

    def _call(self, function: Any, *args: Any, **kwargs: Any) -> Any:
        """One RPC call. Any failure to get a clear answer becomes LedgerDown."""
        for attempt in range(3):
            try:
                return function(*args, **kwargs)
            except (AccountNotFoundException, PrepareTransactionException):
                raise
            except (SdkError, OSError, ValueError) as e:  # also an answer that is not readable
                error = e
                time.sleep(1 + attempt)
        raise LedgerDown(type(error).__name__)

    def _key(self, name: str) -> Keypair:
        """The server's own throwaway testnet keys, made at first use and readable only by this user."""
        with self._lock:
            if self._keys is None:
                keys = json.loads(self.key_file.read_text()) if self.key_file.exists() else {}
                if missing := {n: Keypair.random().secret for n in KEYS if n not in keys}:
                    _write(self.key_file, keys | missing)
                self._keys = {n: Keypair.from_secret(s) for n, s in (keys | missing).items()}
        return self._keys[name]

    def _save(self, **values: Any) -> None:
        with self._lock:
            self.state |= values
            _write(self.file, self.state)

    @property
    def bank(self) -> Any:  # type: ignore[override]
        coin, issuer = self.state["asset"].split(":")
        known = coin in BANK_SERVICE and self.state["asset"] == CIRCLE[coin]
        return {"name": BANK_SERVICE[coin], "coin": coin, "issuer": issuer} if known else None

    def explorer(self, tx: str) -> str:
        return f"{self.explorer_site}/tx/{tx}" if re.fullmatch("[0-9a-f]{64}", tx or "") else ""

    # ---- building and sending ----

    def _account(self, address: str) -> tuple[Any, int]:
        """(account to build a transaction with, its stroops)."""
        key = X.LedgerKey(
            X.LedgerEntryType.ACCOUNT, account=X.LedgerKeyAccount(Keypair.from_public_key(address).xdr_account_id())
        )
        found = self._call(self.rpc.get_ledger_entries, [key]).entries
        if not found:
            raise AccountNotFoundException(address)
        entry = X.LedgerEntryData.from_xdr(found[0].xdr).account
        return Account(address, entry.seq_num.sequence_number.int64), entry.balance.int64

    def fee_money(self) -> int | None:
        """Stroops left in the account that pays the network fees."""
        return self._account(self._key("sender").public_key)[1]

    def refill(self) -> None:
        self.top_up(self._key("sender").public_key, 1)

    def _try_out(self, envelope: Any) -> Any:
        """Nothing is sent. A no without the contract's reason is asked again: that node may be behind."""
        answer = self._call(self.rpc.simulate_transaction, envelope)
        if answer.error and "Error(Contract" not in answer.error:
            time.sleep(5)
            answer = self._call(self.rpc.simulate_transaction, envelope)
        return answer

    def _simulate(self, *call: Any) -> Any:
        builder = TransactionBuilder(self._account(self._key("sender").public_key)[0], PASSPHRASE, BASE_FEE)
        self._invoke(*call)(builder)
        return self._try_out(builder.set_timeout(SEND_SECONDS).build())

    def _sign(
        self, key: Keypair, build: Callable, ours: bool = True, tell: Any = None, unasked: bool = False
    ) -> Prepared:
        """Build, simulate and sign. `ours`: the call goes to our contract. `unasked`: refuse when a contract asks for
        anybody's signature. The dry run writes down what they ask for, and the server's own would count as given."""
        source, held = self._account(key.public_key)
        envelope = self._built(source, build, ours)
        if unasked and any(operation.auth for operation in envelope.transaction.operations):
            raise LedgerRefused("a contract asked for a signature that this payment does not need")
        until, fee = envelope.transaction.preconditions.time_bounds.max_time, envelope.transaction.fee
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

    def _built(self, source: Any, build: Callable, ours: bool, seconds: int = SEND_SECONDS) -> Any:
        """A transaction that was tried out, and that nobody signed yet."""
        builder = TransactionBuilder(source, PASSPHRASE, BASE_FEE).set_timeout(seconds)
        build(builder)
        built = builder.build()
        try:
            return self._call(self.rpc.prepare_transaction, built, self._try_out(built))
        except PrepareTransactionException as e:
            raise self._refusal(e.simulate_transaction_response.error, ours) from None

    def _sign_plain(self, key: Keypair, build: Callable, *others: Any) -> Prepared:
        """A transaction that calls no contract. `others` are further keys that must sign it."""
        builder = TransactionBuilder(self._account(key.public_key)[0], PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        build(builder)
        envelope = builder.build()
        for signer in (key, *others):
            envelope.sign(signer)
        return Prepared(envelope.hash_hex(), envelope.to_xdr(), envelope.transaction.preconditions.time_bounds.max_time)

    @staticmethod
    def _refusal(error: str, ours: bool = True) -> LedgerRefused:
        """Translate a simulation error. Only its first code is from the called contract."""
        found = re.search(r"HostError: Error\(Contract, #(\d+)\)", error or "")
        code = int(found[1]) if found else 0
        if not ours:
            return LedgerRefused(
                "the network refused it: " + ((error or "").splitlines() or ["no reason given"])[0][:200], "", code
            )
        name, text = ERRORS.get(code, ("", "it did not accept this request"))
        if not name:
            print(f"Ledger error without a known code: {(error or '')[:600]}", flush=True)
        return LedgerRefused(text, name, code if name else 0)

    def _invoke(self, function: str, arguments: list, entries: list | None = None, contract: Any = None) -> Callable:
        contract = contract or self.state["contract"]
        return lambda b: b.append_invoke_contract_function_op(contract, function, arguments, entries)

    def send(self, prepared: Prepared) -> None:
        # An odd answer here is no failure: `outcome` decides.
        answer = self._call(self.rpc.send_transaction, prepared.body)
        if answer.error_result_xdr and "INSUFFICIENT_BALANCE" in str(
            X.TransactionResult.from_xdr(answer.error_result_xdr).result.code
        ):
            raise LedgerDown("The account that pays the network fees is out of lumens.")

    def outcome(self, prepared: Prepared) -> str:
        answer = self._call(self.rpc.get_transaction, prepared.tx)
        if answer.result_xdr:
            self._charged[prepared.tx] = X.TransactionResult.from_xdr(answer.result_xdr).fee_charged.int64
        if answer.status == soroban_rpc.GetTransactionStatus.SUCCESS:
            return "done"
        if answer.status == soroban_rpc.GetTransactionStatus.FAILED:
            return "failed"
        return "dead" if answer.latest_ledger_close_time > prepared.valid_until else "unknown"

    def charged(self, tx: str) -> int:
        """The stroops that a finished transaction cost. Told once."""
        return self._charged.pop(tx, 0)

    def receipt(self, tx: str) -> Receipt:
        """What a finished contract call returned, and in which ledger."""
        answer = self._call(self.rpc.get_transaction, tx)
        meta = X.TransactionMeta.from_xdr(answer.result_meta_xdr)
        return Receipt((meta.v4 or meta.v3).soroban_meta.return_value, answer.ledger)

    # ---- paying ----

    def batch_root(self, lines: Sequence[PayLine]) -> bytes:
        return merkle.root([merkle.line_leaf(line, self.state["token"]) for line in lines])

    def _pay_arguments(
        self, root: bytes, lines: Sequence[PayLine], batch: Sequence[PayLine], changed_cents: Any = None
    ) -> list:
        """`changed_cents`: another amount than was approved, for `try_pay`."""
        leaves = [merkle.line_leaf(line, self.state["token"]) for line in batch]
        return [
            scval.to_bytes(root),
            scval.to_vec(
                [
                    scval.to_struct(
                        {
                            "keys": scval.to_vec([scval.to_bytes(k) for k in line.keys]),
                            "seq": scval.to_uint32(line.seq),
                            "payee_hash": scval.to_bytes(line.payee),
                            "amount": scval.to_int128((changed_cents or line.cents) * UNITS_PER_CENT),
                            "due": scval.to_uint64(line.due),
                            "proof": scval.to_vec([scval.to_bytes(p) for p in merkle.proof(leaves, batch.index(line))]),
                        }
                    )
                    for line in lines
                ]
            ),
        ]

    def follow(self, root: bytes, company: str, batch: str, lines: str) -> None:
        """When our batch `root` is paid, `company` pays its own approved `batch` in the same transaction. Anybody may ask
        it: that contract has our code and our coin, so it does nothing that its own approvers did not sign."""
        try:
            X.SCVal.from_xdr(lines)
            known = len(bytes.fromhex(batch)) == 32 and self.code_of(company) == self.state["wasm_hash"]
        except (ValueError, EOFError, binascii.Error):
            known = False
        if not known or self.view(company, "config")["token"].address != self.state["token"]:
            raise LedgerRefused("the next company does not have this contract and this coin")
        follows = self.state.get("follows", {})
        self._save(follows=follows | {root.hex(): follows.get(root.hex(), {}) | {company: [batch, lines]}})

    def to_follow(self, root: bytes, lines: Sequence[PayLine], batch: Sequence[PayLine]) -> str:
        return self._pay_arguments(root, lines, batch)[1].to_xdr()

    def code_of(self, contract: str) -> str:
        """The fingerprint of the code that a contract runs, "" when there is none."""
        key = X.LedgerKey(
            X.LedgerEntryType.CONTRACT_DATA,
            contract_data=X.LedgerKeyContractData(
                Address(contract).to_xdr_sc_address(),
                X.SCVal(X.SCValType.SCV_LEDGER_KEY_CONTRACT_INSTANCE),
                X.ContractDataDurability.PERSISTENT,
            ),
        )
        found = self._call(self.rpc.get_ledger_entries, [key]).entries
        code = found and X.LedgerEntryData.from_xdr(found[0].xdr).contract_data.val.instance.executable.wasm_hash
        return code.hash.hex() if code else ""

    def _pay_with_next(self, ours: list, root: bytes) -> Prepared | None:
        """One transaction through the contracts of the companies that follow, or None: then ours pays alone, as always."""
        follows = self.state.get("follows", {})
        if not (next_ones := follows.get(root.hex())):
            return None

        def together(companies: list) -> Prepared | None:
            bills = [_bills(self.address, *ours), *(_next_bills(c, *next_ones[c]) for c in companies)]
            call = self._invoke("pay_all", [scval.to_vec(bills)], contract=RELAY)
            try:
                return self._sign(self._key("sender"), call, ours=False, unasked=True)
            except LedgerRefused:
                return None

        everyone = list(next_ones)
        found = together(everyone)
        if not found and len(everyone) > 1:  # one of them refuses, and must not hold up the others
            found = next((one for c in everyone if (one := together([c]))), None)
        if found:  # tried once: if the network refuses it after all, the next try is ours alone
            self._save(follows={k: v for k, v in follows.items() if k != root.hex()})
        return found

    def prepare_pay(self, root: bytes, lines: Sequence[PayLine], batch: Sequence[PayLine]) -> Prepared:
        if together := self._pay_with_next(self._pay_arguments(root, lines, batch), root):
            return together
        try:
            return self._sign(self._key("sender"), self._invoke("pay", self._pay_arguments(root, lines, batch)))
        except LedgerRefused as refusal:
            if len(lines) == 1 and self.needs_token(lines[0].address):
                raise LedgerRefused("the supplier's wallet does not accept this token yet") from None
            raise refusal

    def ask_customer(self, payer: str, cents: int, address: str, bills: Sequence[tuple]) -> tuple[str, int]:
        """What a customer signs: (the transaction, how many of our bills it pays). With its invoice go `bills`, each as
        `prepare_pay` takes it, and those of the companies that follow. If one contract refuses them, it is the invoice alone."""
        try:
            source, _ = self._account(payer)
        except AccountNotFoundException:
            raise LedgerRefused("this wallet has no lumens yet, and the network takes its fee in them") from None
        who, to, much = scval.to_address(payer), scval.to_address(address), scval.to_int128(cents * UNITS_PER_CENT)
        token, follows = scval.to_address(self.state["token"]), self.state.get("follows", {})
        ours = [_bills(self.address, *self._pay_arguments(*bill)) for bill in bills]
        theirs = [_next_bills(c, *told) for bill in bills for c, told in follows.get(bill[0].hex(), {}).items()]
        for along in ([*ours, *theirs], ours):
            if along:
                call = self._invoke("collect", [who, token, to, much, scval.to_vec(along)], contract=RELAY)
                try:
                    envelope = self._built(source, call, False, CUSTOMER_SECONDS)
                    return envelope.to_xdr(), sum(len(lines) for _, lines, _ in bills)
                except LedgerRefused:
                    source, _ = self._account(payer)  # building took a number of this account
        call = self._invoke("transfer", [who, to, much], contract=self.state["token"])
        try:
            return self._built(source, call, False, CUSTOMER_SECONDS).to_xdr(), 0
        except LedgerRefused:
            raise LedgerRefused(f"this wallet does not hold {cents / 100:.2f} {self.asset.split(':')[0]}") from None

    def prepare_lock(self, root: bytes, line: PayLine, batch: Sequence[PayLine]) -> Prepared:
        root, lines = self._pay_arguments(root, [line], batch)
        return self._sign(self._key("sender"), self._invoke("lock", [root, lines.vec.sc_vec[0]]))

    def prepare_pay_part(self, keys: Iterable[bytes], to: str) -> Prepared:
        arguments = [scval.to_vec([scval.to_bytes(k) for k in keys]), scval.to_address(to)]
        return self._sign(self._key("sender"), self._invoke("pay_part", arguments))

    def prepare_apply_change(self, payee: bytes) -> Prepared:
        return self._sign(self._key("sender"), self._invoke("apply_change", [scval.to_bytes(payee)]))

    def prepare_remove_approver(self, remove: str) -> Prepared:
        return self._sign(self._key("sender"), self._invoke("apply_approver_change", [optional(remove), optional("")]))

    # ---- reading ----

    def view(self, contract: str, function: str, *arguments: Any) -> Any:
        """The answer of a contract, without sending anything."""
        source = Keypair.from_raw_ed25519_public_key(bytes(32)).public_key  # reading needs no account of ours
        builder = TransactionBuilder(Account(source, 0), PASSPHRASE, BASE_FEE).set_timeout(SEND_SECONDS)
        builder.append_invoke_contract_function_op(contract, function, list(arguments))
        answer = self._try_out(builder.build())
        if answer.error:
            raise self._refusal(answer.error, contract == self.state["contract"])
        return scval.to_native(X.SCVal.from_xdr(answer.results[0].xdr))

    def _own_view(self, function: str, *arguments: Any) -> Any:
        return self.view(self.state["contract"], function, *arguments)

    def paid(self, key: bytes) -> Paid:
        record = self._own_view("paid", scval.to_bytes(key))
        return Paid(_cents(record["total"]), record["count"], record["last_seq"], record["joined"])

    def set_aside(self, key: bytes) -> Aside | None:
        found = self._own_view("set_aside", scval.to_bytes(key))
        if not found:
            return None
        parts = {p["to"].address: _cents(p["amount"]) for p in found["parts"]}
        return Aside(_cents(found["sent"]), parts, found["locked"], found["batch_root"].hex())

    def all_aside(self) -> int:
        return _cents(self._own_view("all_set_aside"))

    def aside_of(self, payee: bytes) -> tuple:
        found = self._own_view("aside_of", scval.to_bytes(payee))
        return _cents(found["now"]), _cents(found["most"])

    def payee(self, payee: bytes) -> str | None:
        found = self._own_view("payee", scval.to_bytes(payee))
        return found and found.address

    def linked_by(self, payee: bytes) -> str | None:
        found = self._own_view("linked_by", scval.to_bytes(payee))
        return found and found.address

    def for_each(self, ask: Callable, items: Iterable) -> dict:
        items = list(items)
        return dict(zip(items, self._pool.map(ask, items)))

    def batch(self, root: bytes) -> BatchView | None:
        b = self._own_view("batch", scval.to_bytes(root))
        if not b:
            return None
        current = self.approvers()
        approvers = tuple(a.address for a in (b["first"], b["second"]) if a and a.address in current)
        return BatchView(
            _cents(b["total"]),
            b["count"],
            b["expires"],
            approvers,
            not b["cancelled"] and b["expires"] > time.time(),
            b["needs_two"],
            b["cancelled"],
        )

    def vouched(self, payee: bytes) -> Vouch | None:
        found = self._own_view("vouched", scval.to_bytes(payee))
        return found and Vouch(found["by"].address, found["code"].hex())

    def people(self) -> dict:
        return {p["address"].address: p["page"].address for p in self._own_view("config")["people"]}

    def approver_change(self, remove: str, add: str, page: str) -> ApproverChange | None:
        c = self._own_view("approver_change", optional(remove), person(add, page))
        return c and ApproverChange(c["by"].address, c["ready_at"])

    def left_for_one(self) -> int:
        return _cents(self._own_view("left_for_one"))

    def change(self, payee: bytes) -> Change | None:
        c = self._own_view("change", scval.to_bytes(payee))
        return c and Change(c["new"].address, c["by"].address, c["ready_at"])

    def paused(self) -> bool:
        return self._own_view("config")["paused"]

    def balance(self) -> int:
        return _cents(self._units_of(self.state["contract"]))

    def holds(self, address: str) -> int:
        return _cents(self._units_of(address))

    def _units_of(self, address: str) -> int:
        return self.view(self.state["token"], "balance", scval.to_address(address))

    def needs_token(self, address: str) -> bool:
        if address.startswith("C"):
            return False  # contracts hold tokens without a trustline
        code, issuer = self.state["asset"].split(":")
        key = X.LedgerKey(
            X.LedgerEntryType.TRUSTLINE,
            trust_line=X.LedgerKeyTrustLine(
                Keypair.from_public_key(address).xdr_account_id(), Asset(code, issuer).to_trust_line_asset_xdr_object()
            ),
        )
        return not self._call(self.rpc.get_ledger_entries, [key]).entries

    def latest_ledger(self) -> int:
        return self._call(self.rpc.get_latest_ledger).sequence

    # ---- events ----

    def _events(self, contract: str, topics: list[list], cursor: str) -> tuple[list, str]:
        """All events from `cursor` ("ledger:N" or an RPC cursor) to now, and the new cursor."""
        filters = [
            soroban_rpc.EventFilter(  # type: ignore[call-arg]  # it takes these names, not the ones of the network
                event_type=soroban_rpc.EventFilterType.CONTRACT,
                contract_ids=[contract],
                topics=[[t if t == "*" else t.to_xdr() for t in row] for row in topics],
            )
        ]
        found = []
        start = int(cursor[7:]) if cursor.startswith("ledger:") else None
        if start is not None:
            start = max(start, self._call(self.rpc.get_health).oldest_ledger + 10)
        while True:
            page = self._call(
                self.rpc.get_events, start_ledger=start, cursor=None if start else cursor, filters=filters, limit=1000
            )
            found += page.events
            start, cursor = None, page.cursor
            if len(page.events) < 1000 and int(cursor.split("-")[0]) >> 32 >= page.latest_ledger - 1:
                return found, cursor

    def find_payment(self, payee: bytes, key: bytes, seq: int) -> str:
        events, _ = self._events(
            self.state["contract"],
            [[scval.to_symbol("payment"), scval.to_bytes(payee)]],
            f"ledger:{self.state['start_ledger']}",
        )
        for event in events:
            value: Any = scval.to_native(X.SCVal.from_xdr(event.value))
            if value["seq"] == seq and key in value["keys"]:
                return event.transaction_hash
        return ""


def _bills(company: str, batch: Any, lines: Any) -> Any:
    """Approved bills of one company, as the relay takes them (contract/relay)."""
    return scval.to_struct({"company": scval.to_address(company), "batch": batch, "lines": lines})


def _next_bills(company: str, batch: str, lines: str) -> Any:
    return _bills(company, scval.to_bytes(bytes.fromhex(batch)), X.SCVal.from_xdr(lines))


def _write(path: Path, values: dict) -> None:
    """Replace a file as a whole, readable only by this user."""
    temporary = path.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(values, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


def _cents(units: int) -> int:
    """Whole cents, as bank statements show."""
    return units // UNITS_PER_CENT
