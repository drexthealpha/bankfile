"""Every kind of request against the real contract on Stellar testnet. Runs only with BANKFILE_TESTNET=1 (some minutes)."""
import os
import time
from pathlib import Path

import pytest
from stellar_sdk import Address, Keypair, auth, scval
from stellar_sdk import xdr as X

from bankfile.ledger import LedgerRefused
from bankfile.ledger.soroban import PASSPHRASE, SorobanLedger, UNITS_PER_CENT
from bankfile.service import Problem, Service
from bankfile.store import Store
from conftest import COMPANY
from helpers import BOLT, OTHER, STEEL, People, pain, sign
from test_payments import balanced

pytestmark = pytest.mark.skipif(not os.environ.get("BANKFILE_TESTNET"), reason="set BANKFILE_TESTNET=1")
WASM = Path(__file__).resolve().parents[2] / "contract" / "wasm"


@pytest.fixture(scope="module")
def people(tmp_path_factory):
    folder = tmp_path_factory.mktemp("net")
    service = Service(Store(folder / "db"), SorobanLedger(folder, WASM / "bankfile.wasm", change_wait=5), COMPANY, wait_seconds=75)
    people = People(service)
    service.open_account("ben")
    print("contract", service.ledger.state["contract"])
    people.wallets = {}
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service._supplier_of(account, name)
        people.wallets[account] = people.enrol(account)
    return people


def linked(people, account):
    return people.service.ledger.payee(bytes.fromhex(people.service._supplier(account)["payee_hash"]))


def test_batch_repeat_statement_and_deposit(people):
    service = people.service
    first = people.pay_file(pain([(STEEL, "Steel", "250.00", "INV-7"), (BOLT, "Bolt", "730.50", "BOLT/88")]))
    assert people.states(first) == [("paid", None)] * 2
    line = people.lines(first)[1]
    assert service.ledger.find_payment(bytes.fromhex(service._supplier(BOLT)["payee_hash"]), bytes.fromhex(line["key"]), 1) == line["tx"]
    assert balanced(service, service.make_statement("ana"))[:2] == (1_000_000, 901_950)
    again = service.upload("ana", "b.xml", pain([(STEEL, "Steel", "100.00", "inv7")], msg="M2"))
    assert people.states(again) == [("held", "repeat")]
    people.signs("ben", "repeat", people.lines(again)[0]["id"])
    batch = service.make_batch("ana", again)
    with pytest.raises(Problem, match="another approver"):
        people.signs("ben", "approve", batch)
    people.signs("carla", "approve", batch)
    assert people.states(again) == [("paid", None)] and people.lines(again)[0]["seq"] == 2
    ledger = service.ledger
    ledger._run(ledger._key("test_token_issuer"), lambda b: b.append_invoke_contract_function_op(ledger.state["token"], "transfer", [
        scval.to_address(ledger._key("test_token_issuer").public_key), scval.to_address(ledger.state["contract"]),
        scval.to_int128(5_000 * UNITS_PER_CENT)]))
    time.sleep(6)
    opening, closing, entries = balanced(service, service.make_statement("ana"))
    assert (opening, closing) == (901_950, 896_950) and [(a, d) for a, d, _ in entries] == [(10_000, "DBIT"), (5_000, "CRDT")]


def test_a_joined_line_uses_up_every_invoice(people):
    service = people.service
    first = people.pay_file(pain([(STEEL, "Steel", "110.00", "G-1 - G-2")], msg="G1"))
    assert people.states(first) == [("paid", None)]
    alone = service.upload("ana", "g.xml", pain([(STEEL, "Steel", "60.00", "G-1"), (STEEL, "Steel", "20.00", "G-2 - G-3")], msg="G2"))
    assert people.states(alone) == [("held", "repeat"), ("held", "many")]
    line = service._batch_lines(service.store.one("SELECT MAX(id) AS id FROM batches")["id"]).popitem()[1]
    with pytest.raises(LedgerRefused) as refused:  # the contract itself refuses the line a second time
        service.ledger.prepare_pay(service.ledger.batch_root([line]), [line], [line])
    assert refused.value.name in ("AlreadyPaid", "OverBatchTotal")


def test_cancel_pause_and_resume(people):
    service = people.service
    file_id = service.upload("ana", "c.xml", pain([(STEEL, "Steel", "1500.00", "INV-20")], msg="M3"))
    batch = service.make_batch("ana", file_id)
    people.signs("ben", "approve", batch)
    people.signs("carla", "cancel", batch)
    assert people.states(file_id) == [("ready", None)]
    people.signs("ben", "pause")
    assert service.ledger.paused()
    with pytest.raises(Problem, match="paused"):
        people.signs("ben", "approve", service.make_batch("ana", file_id))
    people.signs("ben", "resume")
    with pytest.raises(Problem, match="different approver"):
        people.signs("ben", "resume")
    people.signs("carla", "resume")
    for name in ("ben", "carla"):
        people.signs(name, "approve", service.store.one("SELECT MAX(id) AS id FROM batches")["id"])
    assert people.states(file_id) == [("paid", None)]


def test_address_change_by_the_supplier_and_by_two_approvers(people):
    service, old = people.service, people.wallets[BOLT]
    new = Keypair.random()
    token = service.invite(people.user("ben"), BOLT)
    for key in (new, old):  # the new wallet accepts the token, the old wallet asks for the change
        request = service.supplier_next(token, new.public_key)
        service.supplier_signed(token, request["id"], key.public_key, sign(key, request))
    assert linked(people, BOLT) == old.public_key
    time.sleep(12)
    service.recover()
    assert linked(people, BOLT) == new.public_key == service._supplier(BOLT)["address"]

    third = Keypair.random()
    token = service.invite(people.user("ben"), BOLT)
    request = service.supplier_next(token, third.public_key)
    service.supplier_signed(token, request["id"], third.public_key, sign(third, request))
    service.supplier_next(token, third.public_key)
    service.supplier_lost_wallet(token)
    people.signs("ben", "request_change", BOLT)
    people.signs("carla", "request_change", BOLT)
    assert service.ledger.change(bytes.fromhex(service._supplier(BOLT)["payee_hash"])).new == third.public_key
    people.signs("carla", "cancel_change", BOLT)
    service.recover()
    assert linked(people, BOLT) == new.public_key


def test_a_contract_wallet_is_linked_and_paid(people):
    """A C... address signs in its own way and hands back the signed request."""
    service, ledger, owner = people.service, people.service.ledger, Keypair.random()
    sender = ledger._key("sender")
    code = scval.from_bytes(ledger._run(sender, lambda b: b.append_upload_contract_wasm_op((WASM / "test_wallet.wasm").read_bytes())))
    wallet = scval.from_address(ledger._run(sender, lambda b: b.append_create_contract_op(
        code.hex(), sender.public_key, [scval.to_bytes(owner.raw_public_key())]))).address
    service._supplier_of(OTHER, "New BV")
    token = service.invite(people.user("ben"), OTHER)
    request = service.supplier_next(token, wallet)
    assert request["purpose"] == "link" and request["entry"]
    entry = X.SorobanAuthorizationEntry.from_xdr(request["entry"])
    until = auth._get_address_credentials(entry.credentials).signature_expiration_ledger.uint32
    signed = auth.authorize_entry(
        entry, lambda image: scval.to_bytes(owner.sign(auth.authorization_payload_hash(image))), until, PASSPHRASE).to_xdr()

    other = service.ledger.draft("link", [people.wallets[STEEL].public_key, people.keys["ben"].public_key], payee=b"x" * 32,
                                 address=people.wallets[STEEL].public_key)
    for wrong in (b"rubbish", other["entries"][people.wallets[STEEL].public_key].encode()):
        with pytest.raises(LedgerRefused):
            ledger.add_signature({"signers": [wallet], "entries": {wallet: request["entry"]}, "signed": []}, wallet, wrong)
    service.supplier_signed(token, request["id"], wallet, signed.encode())
    people.signs("ben", "link", OTHER)
    file_id = people.pay_file(pain([(OTHER, "New BV", "12.00", "N-1")], msg="M9"))
    assert people.states(file_id) == [("paid", None)] and Address(wallet).address == linked(people, OTHER)
    assert ledger._view(ledger.state["token"], "balance", scval.to_address(wallet)) == 1_200 * UNITS_PER_CENT
