"""Throwaway testnet setup: a company, its token and the real BankFile contract."""

import os
import time

from stellar_sdk import (Account, Asset, Keypair, Network, SorobanServer, TransactionBuilder, scval, xdr)
from stellar_sdk.client.requests_client import RequestsClient
from stellar_sdk.exceptions import AccountNotFoundException
from stellar_sdk.soroban_rpc import GetTransactionStatus

RPC = SorobanServer("https://soroban-testnet.stellar.org")
CHANGE_WAIT = 20  # seconds; short so that the test can see it end
PASS = Network.TESTNET_NETWORK_PASSPHRASE


def fund(*keys):
    for key in keys:
        reply = RequestsClient().get("https://friendbot.stellar.org/", {"addr": key.public_key})
        if reply.status_code != 200:
            raise RuntimeError(f"friendbot said {reply.status_code}")
    for key in keys:
        for attempt in range(30):  # the RPC server can lag behind friendbot
            try:
                RPC.load_account(key.public_key)
                break
            except AccountNotFoundException:
                time.sleep(1)


def send(signer: Keypair, *others, add, prepare=True):
    """Builds, signs, sends one transaction. Returns (hash, response)."""
    builder = TransactionBuilder(RPC.load_account(signer.public_key), PASS, base_fee=10_000)
    tx = add(builder).set_timeout(120).build()
    if prepare:
        tx = RPC.prepare_transaction(tx)
    for key in (signer, *others):
        tx.sign(key)
    sent = RPC.send_transaction(tx)
    done = RPC.poll_transaction(sent.hash, max_attempts=60)
    if done.status != GetTransactionStatus.SUCCESS:
        raise RuntimeError(f"{sent.hash} {done.status} {done.result_xdr}")
    return sent.hash, done


def returned(done) -> xdr.SCVal:
    meta = xdr.TransactionMeta.from_xdr(done.result_meta_xdr)
    return (meta.v4 or meta.v3).soroban_meta.return_value


def make_company(wasm: str) -> dict:
    boss, second, issuer, exchange, sponsor = (Keypair.random() for _ in range(5))
    fund(boss, second, issuer, exchange, sponsor)
    asset = Asset("TESTUSD", issuer.public_key)
    send(exchange, add=lambda b: b.append_change_trust_op(asset), prepare=False)
    send(issuer, add=lambda b: b.append_create_stellar_asset_contract_from_asset_op(asset))
    token = asset.contract_id(PASS)
    _, up = send(boss, add=lambda b: b.append_upload_contract_wasm_op(open(wasm, "rb").read()))
    code = returned(up).bytes.sc_bytes
    _, made = send(boss, add=lambda b: b.append_create_contract_op(code, boss.public_key, [
        scval.to_vec([scval.to_address(boss.public_key), scval.to_address(second.public_key)]),
        scval.to_address(token), scval.to_int128(10**12), scval.to_uint64(CHANGE_WAIT)]))
    contract = scval.from_address(returned(made)).address
    send(issuer, add=lambda b: b.append_invoke_contract_function_op(
        token, "mint", [scval.to_address(contract), scval.to_int128(1000 * 10**7)]))
    return dict(boss=boss, second=second, issuer=issuer, exchange=exchange, sponsor=sponsor,
                token=token, contract=contract)


def pay_supplier(company: dict, payee_hash: bytes, units: int) -> str:
    """One approved line, paid by BankFile itself. Returns the payment hash."""
    line = scval.to_struct({
        "keys": scval.to_vec([scval.to_bytes(os.urandom(32))]), "seq": scval.to_uint32(1),
        "payee_hash": scval.to_bytes(payee_hash), "amount": scval.to_int128(units), "proof": scval.to_vec([])})
    boss, contract = company["boss"], company["contract"]
    root = view(contract, "line_hash", [line])
    expires = int(time.time()) + 3600
    send(boss, add=lambda b: b.append_invoke_contract_function_op(contract, "approve", [
        root, scval.to_int128(units), scval.to_uint32(1), scval.to_uint64(expires), scval.to_address(boss.public_key)]))
    return send(boss, add=lambda b: b.append_invoke_contract_function_op(contract, "pay", [root, scval.to_vec([line])]))[0]


def view(contract, name, args) -> xdr.SCVal:
    source = Keypair.random()
    tx = (TransactionBuilder(Account(source.public_key, 0), PASS)
          .append_invoke_contract_function_op(contract, name, args).set_timeout(60).build())
    reply = RPC.simulate_transaction(tx)
    if reply.error:
        raise RuntimeError(reply.error[:300])
    return xdr.SCVal.from_xdr(reply.results[0].xdr)


def balance(token, who) -> int:
    return scval.from_int128(view(token, "balance", [scval.to_address(who)]))
