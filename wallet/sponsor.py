"""Pays the network fee for suppliers who have no lumens, from a short list.

The company runs this. It never holds a supplier key and can never be a signer
on a supplier's wallet. It is not a company approver either: the supplier's
passkey and an approver's key each sign the link on their own. Testnet only.
"""

import json
import re
import threading
import time

from stellar_sdk import Address, InvokeHostFunction, Keypair, SorobanServer, TransactionBuilder, scval, xdr
from stellar_sdk.auth import authorize_entry
from stellar_sdk.soroban_rpc import GetTransactionStatus

from invites import Refused, Store

PASSPHRASE = "Test SDF Network ; September 2015"
RPC = "https://soroban-testnet.stellar.org"
# Published by the wallet library's makers; see README.
WALLET_CODE = "c514d35ea67eaea9bfc1fb3327854c0c06111bc1ddebd4fe217c504c1004b9e1"
PASSKEY_VERIFIER = "CC7EKIHQP3TN4CARQDND6CEOY2UXLWWC2X5GHTD5NLAT7BG5GPZIOM3F"
KEY_VERIFIER = "CAAVTMCBXEIBPR64EAASKFXERVPYFZA2JYP5A3BG6PESWEFUJX5IHKN4"

LINK_LEDGERS = 17_280  # about one day
TX_SECONDS = 60
MAX_FEE = 10_000_000  # one lumen for one call
MAX_CALLS = 20  # sponsored calls for one wallet in 24 hours


class Sponsor:
    def __init__(self, key: Keypair, company: str, contract: str, token: str, approver: str,
                 store: Store, no_backup_limit: int):
        """`no_backup_limit`: the most, in token units, that the company will
        let build up in a wallet that has no backup."""
        self.key = key
        self.company = company
        self.contract = contract
        self.token = token
        self.approver = approver
        self.store = store
        self.no_backup_limit = no_backup_limit
        self.rpc = SorobanServer(RPC)
        config = scval.to_native(self.view(contract, "config", []))
        self.company_addresses = {a.address for a in config["approvers"]} | {key.public_key, contract}
        self._sending = threading.Lock()  # one account, one sequence number

    # ---- Private links ----

    def invite(self, supplier: str, payee: bytes, fresh=False, **options) -> str:
        """A private link for one supplier. If the supplier is already linked,
        the link leads to the contract's address change, never to a new link."""
        kind = "change" if self.linked_address(payee) else "link"
        return self.store.new_invite(supplier, payee, kind, fresh, **options)

    def linked_address(self, payee: bytes) -> str | None:
        found = scval.to_native(self.view(self.contract, "payee", [scval.to_bytes(payee)]))
        return found.address if found else None

    def invite_info(self, invite: dict) -> dict:
        self._settle(invite)
        wallet = self.store.wallet(invite["passkey"])
        if wallet is None:
            step = "create"
        elif wallet["wallet"] is None:
            step = "making"
        elif not wallet["skipped_backup"] and not self.has_backup(wallet["wallet"]):
            step = "backup"
        else:
            step = invite["kind"]
        return self._info(wallet, step) | {"supplier": invite["supplier"]}

    def wallet_info(self, passkey: str) -> dict:
        wallet = self.store.wallet(passkey)
        if wallet is None or wallet["wallet"] is None:
            raise Refused("This passkey does not open a wallet here.")
        linked = self.linked_address(bytes.fromhex(wallet["payee"])) == wallet["wallet"]
        return self._info(wallet, "ready" if linked else "wait")

    def _info(self, wallet: dict | None, step: str) -> dict:
        address = wallet and wallet["wallet"]
        return self.settings() | {
            "step": step, "wallet": address,
            "balance": show(self.balance(address)) if address else "0",
            "backup": bool(address) and self.has_backup(address),
        }

    def settings(self) -> dict:
        return {
            "company": self.company, "contract": self.contract, "token": self.token, "rpc": RPC,
            "passphrase": PASSPHRASE, "wallet_code": WALLET_CODE, "verifier": PASSKEY_VERIFIER,
            "key_verifier": KEY_VERIFIER, "limit": show(self.no_backup_limit),
        }

    def find_wallet(self, passkey: str) -> dict:
        """Tells a new phone which wallet its passkey opens, in the form the
        wallet library asks an index server. The library checks the answer
        against the chain and asks for the passkey before it trusts it."""
        wallet = self.store.wallet(passkey)
        found = []
        if wallet and wallet["wallet"]:
            found = [{
                "contract_id": wallet["wallet"], "birth_wasm_hash": WALLET_CODE,
                "current_wasm_hash": WALLET_CODE, "derived_address": True, "collision": False,
                "creation_transaction_hash": wallet["tx"], "creation_ledger": wallet["ledger"], "incomplete": False,
            }]
        return {"credentialId": passkey, "contracts": found, "count": len(found), "schema": 2,
                "complete": True, "indexed_through_ledger": self.rpc.get_latest_ledger().sequence}

    # ---- Backup ----

    def has_backup(self, wallet: str) -> bool:
        """True if one signer, that is not a passkey, can act alone. A passkey
        does not count: it stops working when the site's name changes. We
        cannot see whether the supplier kept the backup safe."""
        count = scval.to_native(self.view(wallet, "get_context_rules_count", []))
        for number in range(min(count, 15)):
            try:
                rule = scval.to_native(self.view(wallet, "get_context_rule", [scval.to_uint32(number)]))
            except Refused:
                continue  # removed
            alone = len(rule["signers"]) == 1 and not rule["policies"] and rule["valid_until"] is None
            if alone and rule["context_type"][0] == "Default" and rule["signers"][0][1].address != PASSKEY_VERIFIER:
                return True
        return False

    def held_reason(self, payee: bytes, units: int) -> str | None:
        """Why a payment should wait, or None. The payment server asks this
        before it prepares a batch; the contract does not know this rule."""
        address = self.linked_address(payee)
        if address is None:
            return "This supplier has no linked wallet."
        if self.store.wallet_at(address) is None or self.has_backup(address):
            return None  # the supplier's own wallet, or one with a backup
        if self.balance(address) + units > self.no_backup_limit:
            return (f"This supplier has no backup. The payment would leave more than "
                    f"{show(self.no_backup_limit)} in a wallet that a lost phone could lock for good.")
        return None

    # ---- Linking ----

    def link_request(self, invite: dict) -> dict:
        """The unsigned "pay me at this wallet" request for the supplier."""
        wallet = self._ready_wallet(invite, "link")
        reply = self.simulate(self._link_call(wallet), [])
        entries = reply.results[0].auth
        self.store.save_link_request(wallet["passkey"], entries)
        return {"entry": by_signer(entries, wallet["wallet"]), "expiration": reply.latest_ledger + LINK_LEDGERS}

    def accept_link(self, invite: dict, signed: str) -> None:
        wallet = self._ready_wallet(invite, "link")
        asked = by_signer(json.loads(wallet["link_request"] or "[]"), wallet["wallet"])
        if asked is None or invocation(signed) != invocation(asked) or signer_of(signed) != wallet["wallet"]:
            raise Refused("That signature is for something else.")
        self.store.confirm(invite, signed)

    def accept_change(self, invite: dict) -> None:
        self._ready_wallet(invite, "change")
        self.store.confirm(invite, None)

    def _ready_wallet(self, invite: dict, kind: str) -> dict:
        if invite["kind"] != kind or self.invite_info(invite)["step"] != kind:
            raise Refused("There is nothing to confirm yet.")
        return self.store.wallet(invite["passkey"])

    def approve_link(self, payee: bytes, approver: Keypair) -> str:
        """Run by a company approver after checking, by phone, that the
        supplier made this wallet. The approver's key is not kept here."""
        wallet = self._confirmed(payee)
        if wallet["signed_link"] is None:
            raise Refused("This supplier is linked already. Use the address change.")
        mine = self._approve(by_signer(json.loads(wallet["link_request"]), approver.public_key), approver)
        return self.submit(wallet["wallet"], "link", self._link_call(wallet), [mine, wallet["signed_link"]])

    def _link_call(self, wallet: dict) -> xdr.HostFunction:
        return call(self.contract, "link_payee", [
            scval.to_bytes(bytes.fromhex(wallet["payee"])), scval.to_address(wallet["wallet"]),
            scval.to_address(self.approver)])

    def request_change(self, payee: bytes, approver: Keypair) -> str:
        """Asks the contract to move a linked supplier to the wallet made from
        a change link. Two approvers must each do this; then the wait starts."""
        wallet = self._confirmed(payee)
        func = call(self.contract, "request_change", [
            scval.to_bytes(payee), scval.to_address(wallet["wallet"]), scval.to_address(approver.public_key)])
        entry = by_signer(self.simulate(func, []).results[0].auth, approver.public_key)
        return self.submit(wallet["wallet"], "request_change", func, [self._approve(entry, approver)])

    def apply_change(self, payee: bytes) -> str:
        """Anyone may do this once the contract's wait is over."""
        func = call(self.contract, "apply_change", [scval.to_bytes(payee)])
        return self.submit(self._confirmed(payee)["wallet"], "apply_change", func, [])

    def _confirmed(self, payee: bytes) -> dict:
        wallet = self.store.confirmed_wallet(payee)
        if wallet is None:
            raise Refused("The supplier has not confirmed yet.")
        return wallet

    def _approve(self, entry: str | None, approver: Keypair) -> str:
        if entry is None:
            raise Refused("The contract did not ask for this approver.")
        until = self.rpc.get_latest_ledger().sequence + 60
        return authorize_entry(entry, approver, until, PASSPHRASE).to_xdr()

    # ---- Fee paying ----

    def create(self, invite: dict, func_xdr: str, auth: list[str]) -> str:
        """Pays for the one wallet a link may make."""
        func = xdr.HostFunction.from_xdr(func_xdr)
        self._check_auth(auth)
        self._settle(invite)
        passkey = check_new_wallet(func)
        started = []

        def before_send(tx_hash):
            self.store.start_wallet(invite, passkey, tx_hash)
            started.append(tx_hash)

        try:
            done = self._send(func, auth, before_send)
        except Refused:
            if started:
                self._settle({"passkey": passkey})
            raise
        self._finish(passkey, done)
        return started[0]

    def relay(self, func_xdr: str, auth: list[str]) -> str:
        """Pays for one call by a wallet made here, if it is on the short list."""
        func = xdr.HostFunction.from_xdr(func_xdr)
        wallet, what = self._allowed(func)
        self._check_auth(auth)
        if self.store.calls_today(wallet) >= MAX_CALLS:
            raise Refused("This wallet has used its free calls for today.")
        return self.submit(wallet, what, func, auth)

    def _allowed(self, func: xdr.HostFunction) -> tuple[str, str]:
        if func.invoke_contract is not None:
            target = Address.from_xdr_sc_address(func.invoke_contract.contract_address).address
            name = func.invoke_contract.function_name.sc_symbol.decode()
            args = func.invoke_contract.args
            if self.store.wallet_at(target):  # the wallet changes its own settings
                if any(named & self.company_addresses for named in map(addresses_in, args)):
                    raise Refused("The company must never be able to open a supplier's wallet.")
                return target, name
            if target == self.token and name == "transfer":
                owner = scval.from_address(args[0]).address
                if self.store.wallet_at(owner):
                    return owner, "spend"
        raise Refused("The company does not pay for this call.")

    def _check_auth(self, auth: list[str]) -> None:
        for entry in auth:
            if signer_of(entry) in self.company_addresses | {None}:
                raise Refused("A supplier's request cannot use the company's keys.")

    def submit(self, wallet: str, what: str, func, auth: list[str]) -> str:
        sent = []
        done = self._send(func, auth, sent.append)
        self.store.record_call(wallet, what, sent[0], fee_of(done))
        return sent[0]

    def _send(self, func, auth: list[str], before_send):
        with self._sending:
            sim = self.simulate(func, auth)
            tx = self.rpc.prepare_transaction(self._build(func, auth), sim)
            if tx.transaction.fee > MAX_FEE:
                raise Refused("This call costs too much.")
            tx.sign(self.key)
            before_send(tx.hash_hex())
            sent = self.rpc.send_transaction(tx)
            done = self.rpc.poll_transaction(sent.hash, max_attempts=40)
        if done.status != GetTransactionStatus.SUCCESS:
            raise Refused(f"The network refused it: {sent.hash}")
        return done

    def _finish(self, passkey: str, done) -> None:
        meta = xdr.TransactionMeta.from_xdr(done.result_meta_xdr)
        address = scval.from_address((meta.v4 or meta.v3).soroban_meta.return_value).address
        self.store.finish_wallet(passkey, address, done.ledger)
        self.store.record_call(address, "create", self.store.wallet(passkey)["tx"], fee_of(done))

    def _settle(self, invite: dict) -> None:
        """After a crash, learns from the chain whether a wallet was made."""
        wallet = self.store.wallet(invite["passkey"])
        if wallet is None or wallet["wallet"]:
            return
        done = self.rpc.get_transaction(wallet["tx"])
        if done.status == GetTransactionStatus.SUCCESS:
            self._finish(wallet["passkey"], done)
        elif done.status == GetTransactionStatus.FAILED or time.time() > wallet["sent_at"] + 2 * TX_SECONDS:
            self.store.drop_wallet(wallet["passkey"])
            invite["passkey"] = None

    # ---- Chain helpers ----

    def balance(self, address: str) -> int:
        return scval.from_int128(self.view(self.token, "balance", [scval.to_address(address)]))

    def _build(self, func, auth: list[str]):
        source = self.rpc.load_account(self.key.public_key)
        entries = [xdr.SorobanAuthorizationEntry.from_xdr(e) for e in auth]
        return (TransactionBuilder(source, PASSPHRASE, base_fee=100)
                .append_operation(InvokeHostFunction(func, entries)).set_timeout(TX_SECONDS).build())

    def simulate(self, func, auth: list[str]):
        reply = self.rpc.simulate_transaction(self._build(func, auth))
        if reply.error:
            raise Refused(short_error(reply.error))
        return reply

    def view(self, contract: str, name: str, args: list) -> xdr.SCVal:
        return xdr.SCVal.from_xdr(self.simulate(call(contract, name, args), []).results[0].xdr)


def call(contract: str, name: str, args: list) -> xdr.HostFunction:
    return xdr.HostFunction(
        xdr.HostFunctionType.HOST_FUNCTION_TYPE_INVOKE_CONTRACT,
        invoke_contract=xdr.InvokeContractArgs(
            Address(contract).to_xdr_sc_address(), scval.to_symbol(name).sym, args),
    )


def check_new_wallet(func: xdr.HostFunction) -> str:
    """Accepts only the known wallet code with one passkey as its only signer.
    Returns the passkey's id: the key data is a 65-byte public key, then the id."""
    create = func.create_contract_v2
    code = create and create.executable.wasm_hash
    if not code or code.hash.hex() != WALLET_CODE:
        raise Refused("Only one new wallet of the known kind is paid for.")
    signers, policies = (scval.to_native(a) for a in create.constructor_args)
    if len(signers) != 1 or policies or signers[0][0] != "External" or signers[0][1].address != PASSKEY_VERIFIER:
        raise Refused("A new wallet must start with the supplier's passkey only.")
    return signers[0][2][65:].hex()


def addresses_in(value: xdr.SCVal) -> set[str]:
    """Every address in a value, and every raw 32-byte key written as one."""
    if value.address is not None:
        return {scval.from_address(value).address}
    if value.bytes is not None and len(value.bytes.sc_bytes) == 32:
        return {Keypair.from_raw_ed25519_public_key(value.bytes.sc_bytes).public_key}
    if value.vec is not None:
        return set().union(*map(addresses_in, value.vec.sc_vec))
    if value.map is not None:
        return set().union(*(addresses_in(e.key) | addresses_in(e.val) for e in value.map.sc_map))
    return set()


def signer_of(entry_xdr: str) -> str | None:
    """The address an authorization entry speaks for; None if it borrows the
    fee payer's own signature."""
    cred = xdr.SorobanAuthorizationEntry.from_xdr(entry_xdr).credentials
    plain = cred.address or cred.address_v2
    return Address.from_xdr_sc_address(plain.address).address if plain else None


def by_signer(entries: list[str], address: str) -> str | None:
    return next((e for e in entries if signer_of(e) == address), None)


def invocation(entry_xdr: str) -> str:
    return xdr.SorobanAuthorizationEntry.from_xdr(entry_xdr).root_invocation.to_xdr()


def fee_of(done) -> int:
    return xdr.TransactionResult.from_xdr(done.result_xdr).fee_charged.int64


def show(units: int) -> str:
    return f"{units // 10**7}.{units % 10**7:07d}".rstrip("0").rstrip(".")


def short_error(text: str) -> str:
    codes = re.findall(r"Error\([A-Za-z]+, [#\w]+\)", text)
    return "The network refused it: " + (", ".join(dict.fromkeys(codes)) or text[:200])
