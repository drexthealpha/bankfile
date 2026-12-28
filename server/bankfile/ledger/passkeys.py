"""Suppliers' passkey wallets on the network. The wallet and its checker are OpenZeppelin's contracts, uploaded by the
makers of the wallet library (see web/WALLET.md). Here: what they look like, and which calls name whom."""

from stellar_sdk import Address, InvokeHostFunction, Keypair, scval
from stellar_sdk import xdr as X

from . import LedgerRefused
from .testnet import LUMEN

WALLET_CODE = "c514d35ea67eaea9bfc1fb3327854c0c06111bc1ddebd4fe217c504c1004b9e1"
PASSKEY_VERIFIER = "CC7EKIHQP3TN4CARQDND6CEOY2UXLWWC2X5GHTD5NLAT7BG5GPZIOM3F"
KEY_VERIFIER = "CAAVTMCBXEIBPR64EAASKFXERVPYFZA2JYP5A3BG6PESWEFUJX5IHKN4"
MAX_RULES = 15
NO_SUCH_RULE = 3000  # the wallet's own error number
MAX_SPONSORED_FEE = 1_000 * LUMEN  # for one call of a supplier; storage prices jump


class Passkeys:
    passkeys = True

    def has_backup(self, wallet):
        """True if one signer that is not a passkey can act alone. A passkey does not count, because it stops working
        when the site's name changes. Nobody can see whether the supplier kept the backup safe."""
        for number in range(min(self.view(wallet, "get_context_rules_count"), MAX_RULES)):
            try:
                rule = self.view(wallet, "get_context_rule", scval.to_uint32(number))
            except LedgerRefused as refusal:
                if refusal.code == NO_SUCH_RULE:
                    continue  # removed
                raise
            alone = len(rule["signers"]) == 1 and not rule["policies"] and rule["valid_until"] is None
            if alone and rule["context_type"][0] == "Default" and rule["signers"][0][1].address != PASSKEY_VERIFIER:
                return True
        return False

    def prepare_sponsored(self, func, entries):
        """A supplier's or an approver's own call. This server only pays the fee."""
        if not self.is_open():
            self._fund(self._key("sender").public_key)  # an approver makes the wallet before anything else is paid
        return self._sign(
            self._key("sender"),
            lambda b: b.append_operation(InvokeHostFunction(func, entries)),
            ours=False,
            max_fee=MAX_SPONSORED_FEE,
        )

    def company_addresses(self):
        """None of these may ever be able to open a supplier's wallet. Asked each time, because approvers can change."""
        return {*self.approvers(), self._key("sender").public_key, self.state["contract"]}


def new_wallet_passkey(func):
    """The passkey's id, if this call makes one wallet of the known kind with that passkey as its only signer. Else ""."""
    create = func.create_contract_v2
    code = create and create.executable.wasm_hash
    if not code or code.hash.hex() != WALLET_CODE or len(create.constructor_args) != 2:
        return ""
    signers, policies = (scval.to_native(a) for a in create.constructor_args)
    if len(signers) != 1 or policies or signers[0][0] != "External" or signers[0][1].address != PASSKEY_VERIFIER:
        return ""
    return signers[0][2][65:].hex()  # the key data is a public key of 65 bytes, then the id


def called(func):
    """(contract, function name, arguments) of a contract call, or None."""
    call = func.invoke_contract
    return call and (
        Address.from_xdr_sc_address(call.contract_address).address,
        call.function_name.sc_symbol.decode(),
        call.args,
    )


def addresses_in(value):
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


def signer_of(entry):
    """The address an authorization entry speaks for; None if it borrows the fee payer's own signature."""
    plain = entry.credentials.address or entry.credentials.address_v2
    return Address.from_xdr_sc_address(plain.address).address if plain else None


def read_call(func, auth):
    """The call and its signed entries from the base64 text that the wallet library sends. Raises ValueError."""
    try:
        return X.HostFunction.from_xdr(func), [X.SorobanAuthorizationEntry.from_xdr(entry) for entry in auth]
    except (EOFError, TypeError, AttributeError) as e:
        raise ValueError("unreadable call") from e
