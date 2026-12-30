"""Hashes, batch tree and testnet calls for the bankfile contract.

The first half needs no network and is the reference for INTERFACE.md.
"""

import hashlib
import hmac
import re
import time

import requests
from stellar_sdk import (
    Address,
    FeeBumpTransaction,
    FeeBumpTransactionEnvelope,
    Keypair,
    Network,
    SorobanServer,
    StrKey,
    TransactionBuilder,
    scval,
    xdr,
)
from stellar_sdk.auth import authorize_entry, authorize_invocation
from stellar_sdk.exceptions import BaseRequestError, PrepareTransactionException
from stellar_sdk.soroban_rpc import GetTransactionStatus, SendTransactionStatus

PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE
RPC_URL = "https://soroban-testnet.stellar.org"
NO_REFERENCE = bytes(32)
MAX_PLAIN_FEE = 2**32 - 1  # stroops, about 429 lumens
ERRORS = (
    "BadSetup NotApprover Paused BadAmount Overflow NoReference Unused7 NotLinked SamePerson "
    "NoChange ChangePending TooEarly BadAddress BatchNotFound BatchExpired BatchCancelled BadExpiry "
    "BatchMismatch SecondApprovalNeeded LineNotInBatch AlreadyPaid RepeatNotApproved BadSequence "
    "OverBatchTotal NoLines NotPaused AlreadyApproved TooManyKeys RepeatedKey TooFewApprovers OnlyLinkerApproved "
    "NotVouched NothingToAssign AssignedApart NoOffer NotCovered OverAsideLimit PartTooSmall"
).split()


# ---- Hashes ----


def _keyed_hash(salt, *parts):
    data = b"".join(len(p).to_bytes(4, "big") + p for p in (part.encode() for part in parts))
    return hmac.new(salt, data, hashlib.sha256).digest()


def payee_hash(salt, company, supplier):
    return _keyed_hash(salt, "payee", company, supplier)


IN_FRONT = (  # words that some people write before the number and others leave out
    "INVOICE|INV|BILL|RECHNUNG|RG|FACTURE|FACTURA|FATTURA|FATURA|FACTUUR|FAKTUUR|FAKTURA|NUMBER|NUMMER|NUM|NO|NR|REF"
)


def payment_key(salt, company, supplier, invoice):
    """The key of an invoice, or NO_REFERENCE when the reference has no letters or digits."""
    reference = re.sub(r"[^A-Z0-9]", "", invoice.upper())
    reference = re.sub(rf"^(?:{IN_FRONT})+(?=[0-9])", "", reference).translate(str.maketrans("OIL", "011"))
    reference = re.sub(r"^0+(?=.)", "", reference)
    return _keyed_hash(salt, "key", company, supplier, reference) if reference else NO_REFERENCE


def code_message(contract, payee, address):
    """What the holder of the code signs: pay this payee of this contract at this address."""
    return scval.to_address(contract).to_xdr_bytes() + payee + scval.to_address(address).to_xdr_bytes()


def line_hash(line, address, token):
    return hashlib.sha256(
        b"\0"
        + len(line["keys"]).to_bytes(4, "big")
        + b"".join(line["keys"])
        + line["seq"].to_bytes(4, "big")
        + line["payee_hash"]
        + line["amount"].to_bytes(16, "big", signed=True)
        + line.get("due", 0).to_bytes(8, "big")
        + scval.to_address(address).to_xdr_bytes()
        + scval.to_address(token).to_xdr_bytes()
    ).digest()


def seal(lines, addresses, token):
    """Returns (root, lines with proofs). `addresses` maps payee_hash to address."""
    level = [line_hash(line, addresses[line["payee_hash"]], token) for line in lines]
    proofs, places = [[] for _ in lines], list(range(len(lines)))
    while len(level) > 1:
        for i, place in enumerate(places):
            if place ^ 1 < len(level):
                proofs[i].append(level[place ^ 1])
            places[i] = place // 2
        level = [
            hashlib.sha256(b"\1" + b"".join(sorted(pair))).digest() if len(pair) == 2 else pair[0]
            for pair in (level[i : i + 2] for i in range(0, len(level), 2))
        ]
    return level[0], [{**line, "proof": proof} for line, proof in zip(lines, proofs)]


def line_value(line):
    """A line as the contract's `Line` struct (fields in name order)."""
    return scval.to_struct(
        {
            "amount": scval.to_int128(line["amount"]),
            "due": scval.to_uint64(line.get("due", 0)),
            "keys": scval.to_vec([scval.to_bytes(k) for k in line["keys"]]),
            "payee_hash": scval.to_bytes(line["payee_hash"]),
            "proof": scval.to_vec([scval.to_bytes(p) for p in line["proof"]]),
            "seq": scval.to_uint32(line["seq"]),
        }
    )


# ---- Testnet ----


class Refused(Exception):
    """The network or the contract refused a call."""


class Testnet:
    def __init__(self):
        self.rpc = SorobanServer(RPC_URL)
        self.pages = {}  # {address: a function that signs its entry}, used whenever the contract asks for it
        self.page_keys = {}  # {address of a person: the key of that person's page}

    def fund(self, *people):
        for person in people:
            for attempt in range(6):
                try:
                    url = "https://friendbot.stellar.org"
                    requests.get(url, params={"addr": person.public_key}, timeout=60).raise_for_status()
                    break
                except requests.RequestException:
                    if attempt == 5:
                        raise
                    time.sleep(5)

    def person(self, who, approves=True):
        """Someone of the company, as the contract wants to know them. An approver gets a page key of its own. In a real
        service each person's page makes that key and keeps it."""
        page = self.page_keys[who.public_key] = Keypair.random() if approves else who
        if approves:
            self.fund(page)
        self.pages[page.public_key] = sign_as(page)
        address, page = scval.to_address(who.public_key), scval.to_address(page.public_key)
        return scval.to_struct({"address": address, "page": page})

    @staticmethod
    def ask(function, *args):
        """Calls the public RPC server, and tries again while it is too busy to answer."""
        for wait in (2, 5, 10, 20, None):
            try:
                return function(*args)
            except (BaseRequestError, requests.RequestException):
                if wait is None:
                    raise
                time.sleep(wait)

    def builder(self, source):
        account = self.ask(self.rpc.load_account, source.public_key)
        return TransactionBuilder(account, PASSPHRASE, base_fee=2000).set_timeout(180)

    def send(self, tx, *signers):
        """Signs, sends and waits. Returns (hash, result) whether it succeeded or failed on the ledger."""
        fee = tx.transaction.fee
        if fee > MAX_PLAIN_FEE:  # only a fee bump has room for it
            tx.transaction.fee = 100
        for signer in signers:
            tx.sign(signer)
        if fee > MAX_PLAIN_FEE:
            tx = FeeBumpTransactionEnvelope(FeeBumpTransaction(signers[0], fee + 100_000, tx), PASSPHRASE)
            tx.sign(signers[0])
        sent = self.ask(self.rpc.send_transaction, tx)
        if sent.status != SendTransactionStatus.PENDING:
            code = sent.error_result_xdr and xdr.TransactionResult.from_xdr(sent.error_result_xdr).result.code.name
            raise Refused(f"not accepted: {sent.status.value} {code}")
        for _ in range(90):
            result = self.ask(self.rpc.get_transaction, sent.hash)
            if result.status != GetTransactionStatus.NOT_FOUND:
                return sent.hash, result
            time.sleep(1)
        raise TimeoutError(sent.hash)

    def classic(self, builder, *signers):
        tx_hash, result = self.send(builder.build(), *signers)
        if result.status != GetTransactionStatus.SUCCESS:
            raise Refused(f"{tx_hash} {result.result_xdr}")
        return tx_hash

    def prepare(self, tx):
        try:
            return self.ask(self.rpc.prepare_transaction, tx)
        except PrepareTransactionException as error:
            raise Refused(error.simulate_transaction_response.error) from error

    def _prepare(self, build, cosigners):
        """Simulates, adds the co-signers' signatures, and simulates again with them."""
        simulation = self.ask(self.rpc.simulate_transaction, build(None))
        if simulation.error:
            raise Refused(simulation.error)
        auth = []
        for raw in simulation.results[0].auth or []:
            entry = xdr.SorobanAuthorizationEntry.from_xdr(raw)
            credentials = entry.credentials.address or entry.credentials.address_v2
            if credentials is not None:
                who = Address.from_xdr_sc_address(credentials.address)
                entry = (self.pages | cosigners)[who.address](entry, simulation.latest_ledger + 200)
            auth.append(entry)
        return self.prepare(build(auth))

    def call(self, source, contract, function, args, cosigners=None):
        """Calls a contract. `cosigners` maps an address to a function that signs its entry."""

        def build(auth):
            return self.builder(source).append_invoke_contract_function_op(contract, function, args, auth).build()

        tx_hash, result = self.send(self._prepare(build, cosigners or {}), source)
        if result.status != GetTransactionStatus.SUCCESS:
            raise Refused(f"{tx_hash} {refusal(result)}")
        return tx_hash, result

    def view(self, source, contract, function, args):
        tx = self.builder(source).append_invoke_contract_function_op(contract, function, args).build()
        simulation = self.ask(self.rpc.simulate_transaction, tx)
        if simulation.error:
            raise Refused(simulation.error)
        return scval.to_native(simulation.results[0].xdr)

    def deploy(self, source, wasm, args):
        """Uploads the code and creates a contract. Returns (hash, contract id, [upload fee, create fee])."""
        steps = (
            lambda builder: builder.append_upload_contract_wasm_op(wasm),
            lambda builder: builder.append_create_contract_op(
                hashlib.sha256(wasm).digest(), source.public_key, constructor_args=args
            ),
        )
        fees = []
        for step in steps:
            tx = step(self.builder(source)).build()
            tx_hash, result = self.send(self.prepare(tx), source)
            if result.status != GetTransactionStatus.SUCCESS:
                raise Refused(f"{tx_hash} {refusal(result)}")
            fees.append(fee_xlm(result))
        meta = xdr.TransactionMeta.from_xdr(result.result_meta_xdr)
        return tx_hash, scval.from_address(meta.v4.soroban_meta.return_value).address, fees


def sign_as(person: Keypair):
    """Signs an authorization entry as a normal account."""
    return lambda entry, until: authorize_entry(entry, person, until, PASSPHRASE)


def signed_apart(person: Keypair, contract, function, args, until):
    """Authorization by an account that does not send the transaction, made without a simulation. Returns the entry and
    the ledger entries that it touches."""
    call = signed_by_source(contract, function, args).root_invocation
    entry = authorize_invocation(person, None, until, call, PASSPHRASE)
    credentials = entry.credentials.address or entry.credentials.address_v2
    nonce = xdr.SCVal(xdr.SCValType.SCV_LEDGER_KEY_NONCE, nonce_key=xdr.SCNonceKey(credentials.nonce))
    used = xdr.LedgerKeyContractData(credentials.address, nonce, xdr.ContractDataDurability.TEMPORARY)
    account = xdr.LedgerKeyAccount(person.xdr_account_id())
    return entry, [
        xdr.LedgerKey(xdr.LedgerEntryType.CONTRACT_DATA, contract_data=used),
        xdr.LedgerKey(xdr.LedgerEntryType.ACCOUNT, account=account),
    ]


def sign_as_wallet(owner: Keypair):
    """Signs an authorization entry as the test contract wallet owned by `owner`."""

    def signature(preimage):
        return scval.to_bytes(owner.sign(hashlib.sha256(preimage.to_xdr_bytes()).digest()))

    return lambda entry, until: authorize_entry(entry, signature, until, PASSPHRASE)


def fee_xlm(result):
    """What a transaction really cost, in lumens."""
    return xdr.TransactionResult.from_xdr(result.result_xdr).fee_charged.int64 / 10_000_000


def refusal(result):
    """Why a call failed on the ledger: the contract's error name, or the host's error."""
    found = []
    raw = list(getattr(result.events, "diagnostic_events_xdr", None) or [])
    raw += list(getattr(result, "diagnostic_events_xdr", None) or [])
    for item in raw:
        body = xdr.DiagnosticEvent.from_xdr(item).event.body.v0
        for value in [*body.topics, body.data]:
            if value.type == xdr.SCValType.SCV_ERROR:
                if value.error.contract_code is not None:
                    return ERRORS[value.error.contract_code.uint32 - 1]
                found.append(f"{value.error.type.name}/{value.error.code.name}")
    outcome = xdr.TransactionResult.from_xdr(result.result_xdr).result
    if not found and outcome.results:
        found.append(outcome.results[0].tr.invoke_host_function_result.code.name)
    return found[0] if found else outcome.code.name


# ---- Calls that skip simulation, so that the ledger itself refuses them ----


def data_key(contract, *key):
    """Ledger key of a persistent contract entry, for example data_key(id, "Paid", key)."""
    name, *rest = key
    value = scval.to_vec([scval.to_symbol(name), *(scval.to_bytes(r) if isinstance(r, bytes) else r for r in rest)])
    return _contract_data(contract, value)


def change_id(remove, add):
    """How the contract names a change of its people: the hash of who leaves and who joins."""
    return hashlib.sha256(scval.to_vec([remove, add]).to_xdr_bytes()).digest()


def who_in(value):
    """The address in an optional address or person."""
    if value.map is not None:
        return value.map.sc_map[0].val
    return value if value.address is not None else None


def instance_key(contract):
    return _contract_data(contract, xdr.SCVal(xdr.SCValType.SCV_LEDGER_KEY_CONTRACT_INSTANCE))


def balance_key(token, asset, holder):
    if StrKey.is_valid_contract(holder):
        return _contract_data(token, scval.to_vec([scval.to_symbol("Balance"), scval.to_address(holder)]))
    return xdr.LedgerKey(
        xdr.LedgerEntryType.TRUSTLINE,
        trust_line=xdr.LedgerKeyTrustLine(
            Keypair.from_public_key(holder).xdr_account_id(), asset.to_trust_line_asset_xdr_object()
        ),
    )


def code_key(wasm):
    return xdr.LedgerKey(
        xdr.LedgerEntryType.CONTRACT_CODE,
        contract_code=xdr.LedgerKeyContractCode(xdr.Hash(hashlib.sha256(wasm).digest())),
    )


def signed_by_source(contract, function, args):
    """Authorization by the account that sends the transaction."""
    call = xdr.InvokeContractArgs(scval.to_address(contract).address, scval.to_symbol(function).sym, args)
    return xdr.SorobanAuthorizationEntry(
        xdr.SorobanCredentials(xdr.SorobanCredentialsType.SOROBAN_CREDENTIALS_SOURCE_ACCOUNT),
        xdr.SorobanAuthorizedInvocation(
            xdr.SorobanAuthorizedFunction(
                xdr.SorobanAuthorizedFunctionType.SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN, contract_fn=call
            ),
            [],
        ),
    )


def _contract_data(contract, value):
    return xdr.LedgerKey(
        xdr.LedgerEntryType.CONTRACT_DATA,
        contract_data=xdr.LedgerKeyContractData(
            scval.to_address(contract).address, value, xdr.ContractDataDurability.PERSISTENT
        ),
    )


def soroban_data(read_only, read_write, instructions=60_000_000, fee=50_000_000):
    footprint = xdr.LedgerFootprint(read_only, read_write)
    resources = xdr.SorobanResources(footprint, xdr.Uint32(instructions), xdr.Uint32(150_000), xdr.Uint32(60_000))
    return xdr.SorobanTransactionData(xdr.SorobanTransactionDataExt(0), resources, xdr.Int64(fee))
