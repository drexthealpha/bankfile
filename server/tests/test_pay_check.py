"""The customer's browser believes nothing the server says: it signs this amount for this address, once, or nothing."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from stellar_sdk import Account, Address, Asset, Keypair, StrKey, TransactionBuilder, scval
from stellar_sdk import xdr as X

from bankfile.ledger.testnet import PASSPHRASE, RELAY

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
WALLET, THIEF, ISSUER = (Keypair.random().public_key for _ in range(3))
COIN, TO = Asset("USD", ISSUER), StrKey.encode_muxed_contract(bytes(32) + (42).to_bytes(8))
TOKEN = COIN.contract_id(PASSPHRASE)
ASKED = {"address": TO, "asset": f"USD:{ISSUER}", "amount": "1000.00"}


def call(contract, name, *words):
    return X.InvokeContractArgs(Address(contract).to_xdr_sc_address(), X.SCSymbol(name.encode()), list(words))


def transfer(to=TO, units=10**10, source=WALLET):
    return call(TOKEN, "transfer", scval.to_address(source), scval.to_address(to), scval.to_int128(units))


def collect(to=TO, units=10**10, relay=RELAY):
    who = [scval.to_address(WALLET), scval.to_address(TOKEN), scval.to_address(to)]
    return call(relay, "collect", *who, scval.to_int128(units), scval.to_vec([]))


def signs(what, *inner):
    kind = X.SorobanAuthorizedFunctionType.SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN
    return X.SorobanAuthorizedInvocation(X.SorobanAuthorizedFunction(kind, contract_fn=what), [*map(signs, inner)])


def answer(what, *inner, signed=None, times=1, source=WALLET):
    own = X.SorobanCredentials(X.SorobanCredentialsType.SOROBAN_CREDENTIALS_SOURCE_ACCOUNT)
    entry = X.SorobanAuthorizationEntry(own, signs(signed or what, *inner))
    builder = TransactionBuilder(Account(source, 1), PASSPHRASE).set_timeout(60)
    for _ in range(times):
        name, contract = what.function_name.sc_symbol.decode(), Address.from_xdr_sc_address(what.contract_address)
        builder.append_invoke_contract_function_op(contract.address, name, what.args, [entry])
    runner = ["node", str(Path(__file__).with_name("pay_runner.js"))]
    given = json.dumps([builder.build().to_xdr(), WALLET, ASKED])
    return subprocess.run(runner, text=True, capture_output=True, timeout=60, input=given, check=True).stdout.strip()


def test_an_honest_payment_is_signed_with_bills_and_without():
    assert answer(transfer()) == answer(collect(), transfer()) == "ok"


@pytest.mark.parametrize(
    "what, inner, more",
    [
        (transfer(to=THIEF), [], {}),
        (transfer(units=10**11), [], {}),
        (transfer(), [], {"times": 2}),
        (transfer(), [], {"source": THIEF}),
        (transfer(), [transfer(to=THIEF)], {}),
        (transfer(), [], {"signed": transfer(to=THIEF)}),
        (collect(to=THIEF), [transfer(to=THIEF)], {}),
        (collect(units=10**11), [transfer(units=10**11)], {}),
        (collect(relay=TOKEN), [transfer()], {}),
        (collect(), [], {}),
        (collect(), [transfer(to=THIEF)], {}),
        (collect(), [transfer(), transfer(to=THIEF)], {}),
    ],
)
def test_anything_else_is_not(what, inner, more):
    assert "something else" in answer(what, *inner, **more)
