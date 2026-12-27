"""Every kind of request against the real contract on Stellar testnet. Runs only with BANKFILE_TESTNET=1 (some minutes)."""

import os
import shutil
import time
from pathlib import Path

import pytest
from conftest import COMPANY
from helpers import BOLT, OTHER, STEEL, People, pain, sign
from stellar_sdk import Address, Asset, Keypair, MuxedAccount, auth, scval
from stellar_sdk import xdr as X
from test_approver_check import browser
from test_payments import balanced

from bankfile.ledger import LedgerDown, LedgerRefused
from bankfile.ledger.soroban import PASSPHRASE, UNITS_PER_CENT, SorobanLedger
from bankfile.ledger.testnet import CIRCLE
from bankfile.service import Company, Problem, Service
from bankfile.store import Store

pytestmark = pytest.mark.skipif(not os.environ.get("BANKFILE_TESTNET"), reason="set BANKFILE_TESTNET=1")
WASM = Path(__file__).resolve().parents[2] / "contract" / "wasm"


@pytest.fixture(scope="module")
def people(tmp_path_factory):
    folder = tmp_path_factory.mktemp("net")
    service = Service(
        Store(folder / "db"),
        SorobanLedger(folder, Path(os.environ.get("BANKFILE_WASM", WASM / "bankfile.wasm")), change_wait=5, window=1),
        COMPANY,
        wait_seconds=75,
    )
    people = People(service)
    service.open_account("ben")
    print("contract", service.ledger.state["contract"])
    people.wallets = {}
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service._supplier_of(account, name)
        people.wallets[account] = people.enrol(account)
    return people


def check_as_the_browser_does(people, purpose, subject):
    """The approver's own check, with the real contract asked over the network."""
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    answer = browser(
        people.service.begin(people.user("ben"), purpose, str(subject)), purpose, people.keys["ben"].public_key
    )
    assert "ok" in answer and answer["ok"]["onNetwork"], answer
    return dict(answer["ok"]["facts"])


def linked(people, account):
    return people.service.ledger.payee(bytes.fromhex(people.service._supplier(account)["payee_hash"]))


def test_batch_repeat_statement_and_deposit(people):
    service = people.service
    first = people.pay_file(pain([(STEEL, "Steel", "250.00", "INV-7"), (BOLT, "Bolt", "730.50", "BOLT/88")]))
    assert people.states(first) == [("paid", None)] * 2
    line = people.lines(first)[1]
    assert (
        service.ledger.find_payment(bytes.fromhex(service._supplier(BOLT)["payee_hash"]), bytes.fromhex(line["key"]), 1)
        == line["tx"]
    )
    assert balanced(service, service.make_statement("ana"))[:2] == (1_000_000, 901_950)
    again = service.upload("ana", "b.xml", pain([(STEEL, "Steel", "100.00", "inv7")], msg="M2"))
    assert people.states(again) == [("held", "repeat")]
    people.signs("ben", "repeat", people.lines(again)[0]["id"])
    batch = service.make_batch("ana", again)
    with pytest.raises(Problem, match="another approver"):
        people.signs("ben", "approve", batch)
    people.signs("carla", "approve", batch)
    assert people.states(again) == [("batched", None)]  # carla linked this supplier, so she is not enough
    people.signs("ben", "approve", batch)
    assert people.states(again) == [("paid", None)] and people.lines(again)[0]["seq"] == 2
    ledger = service.ledger
    ledger._run(
        ledger._key("test_token_issuer"),
        lambda b: b.append_invoke_contract_function_op(
            ledger.state["token"],
            "transfer",
            [
                scval.to_address(ledger._key("test_token_issuer").public_key),
                scval.to_address(ledger.state["contract"]),
                scval.to_int128(5_000 * UNITS_PER_CENT),
            ],
        ),
    )
    time.sleep(6)
    opening, closing, entries = balanced(service, service.make_statement("ana"))
    assert (opening, closing) == (901_950, 896_950) and [(a, d) for a, d, _ in entries] == [
        (10_000, "DBIT"),
        (5_000, "CRDT"),
    ]


def test_customers_pay_the_receiving_account(people):
    """The memo of an ordinary payment comes back, an M... address too, a foreign token bounces, and the money ends in the contract."""
    service, ledger = people.service, people.service.ledger
    issuer, asset = ledger._key("test_token_issuer"), Asset(*ledger.asset.split(":"))
    tx = ledger.play_customer(12_345, "RF18539007547034")
    ledger._run(
        issuer,
        lambda b: b.append_payment_op(MuxedAccount(ledger.receiver(), 2026).account_muxed, asset, "3.0000001"),
        result=False,
        contract=False,
    )
    forged = Keypair.random()
    ledger._fund(forged.public_key)
    with pytest.raises(LedgerDown):
        ledger._run(
            forged,
            lambda b: b.append_payment_op(ledger.receiver(), Asset("EUR", forged.public_key), "9"),
            result=False,
            contract=False,
        )
    ledger._run(
        forged, lambda b: b.append_payment_op(ledger.receiver(), Asset.native(), "9"), result=False, contract=False
    )
    time.sleep(6)
    before = ledger.balance()
    service.receive()
    assert ledger._units_of(ledger.receiver()) == 0 and ledger.balance() == before
    service.receive()  # moving the money is not income
    found = service.store.all("SELECT * FROM movements WHERE kind='deposit' AND statement_id IS NULL ORDER BY id")
    assert [(m["cents"], m["memo"], m["tx"] == tx, m["payer"][:1]) for m in found] == [
        (12_345, "RF18539007547034", True, "G"),
        (300, "2026", False, ""),
    ]
    opening, closing, entries = balanced(service, service.make_statement("ana"))
    assert closing - opening == 12_645 and [(a, d) for a, d, _ in entries] == [(12_345, "CRDT"), (300, "CRDT")]


def test_a_joined_line_uses_up_every_invoice(people):
    service = people.service
    first = people.pay_file(pain([(STEEL, "Steel", "110.00", "G-1 - G-2")], msg="G1"))
    assert people.states(first) == [("paid", None)]
    alone = service.upload(
        "ana", "g.xml", pain([(STEEL, "Steel", "60.00", "G-1"), (STEEL, "Steel", "20.00", "G-2 - G-3")], msg="G2")
    )
    assert people.states(alone) == [("held", "repeat"), ("held", "many")]
    line = service._batch_lines(service.store.one("SELECT MAX(id) AS id FROM batches")["id"]).popitem()[1]
    with pytest.raises(LedgerRefused) as refused:  # the contract itself refuses the line a second time
        service.ledger.prepare_pay(service.ledger.batch_root([line]), [line], [line])
    assert refused.value.name in ("AlreadyPaid", "OverBatchTotal")


def test_who_linked_a_supplier_cannot_pay_it_alone(people):
    service, ledger = people.service, people.service.ledger
    batch = service.make_batch("ana", service.upload("ana", "l.xml", pain([(BOLT, "Bolt", "13.00", "L-1")], msg="L1")))
    people.signs("carla", "approve", batch)
    lines = list(service._batch_lines(batch).values())
    with pytest.raises(LedgerRefused) as refused:  # the contract itself, asked by a server that skips its own check
        ledger.prepare_pay(bytes.fromhex(service._batch(batch)["root"]), lines, lines)
    assert refused.value.name == "OnlyLinkerApproved"
    people.signs("ben", "approve", batch)
    assert service._batch(batch)["state"] == "done"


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


def test_an_approver_is_replaced_and_old_approvals_stop_counting(people):
    service, ben, dora = people.service, people.keys["ben"].public_key, people.add("dora")
    file_id = service.upload("ana", "d.xml", pain([(STEEL, "Steel", "1700.00", "INV-30")], msg="D1"))
    batch, change = service.make_batch("ana", file_id), f"{ben}>{dora}"
    check_as_the_browser_does(people, "approve", batch)
    people.signs("ben", "approve", batch)
    facts = check_as_the_browser_does(people, "approver_request", change)
    assert facts["Leaves"].startswith(ben) and facts["Joins"].startswith(dora)
    assert check_as_the_browser_does(people, "approver_request", f">{dora}")["Leaves"] == "nobody"
    for name in ("ben", "carla"):
        people.signs(name, "approver_request", change)
    time.sleep(12)
    people.signs("dora", "approver_apply", change)
    assert service.ledger.approvers() == [people.keys["carla"].public_key, dora]
    people.signs("carla", "approve", batch)
    assert people.states(file_id) == [("batched", None)]  # ben's approval no longer counts
    people.signs("dora", "approve", batch)
    assert people.states(file_id) == [("paid", None)]
    people.keys["ben"] = people.keys["dora"]  # the tests below let "ben" sign
    service.store.run("UPDATE users SET address=NULL WHERE name='dora'")
    service.store.run("UPDATE users SET address=? WHERE name='ben'", dora)


def test_a_contract_wallet_is_linked_and_paid(people):
    """A C... address signs in its own way and hands back the signed request."""
    service, ledger, owner = people.service, people.service.ledger, Keypair.random()
    sender = ledger._key("sender")
    code = scval.from_bytes(
        ledger._run(sender, lambda b: b.append_upload_contract_wasm_op((WASM / "test_wallet.wasm").read_bytes()))
    )
    wallet = scval.from_address(
        ledger._run(
            sender,
            lambda b: b.append_create_contract_op(
                code.hex(), sender.public_key, [scval.to_bytes(owner.raw_public_key())]
            ),
        )
    ).address
    service._supplier_of(OTHER, "New BV")
    token = service.invite(people.user("carla"), OTHER)
    request = service.supplier_next(token, wallet)
    assert request["purpose"] == "link" and request["entry"]
    entry = X.SorobanAuthorizationEntry.from_xdr(request["entry"])
    until = auth._get_address_credentials(entry.credentials).signature_expiration_ledger.uint32
    signed = auth.authorize_entry(
        entry, lambda image: scval.to_bytes(owner.sign(auth.authorization_payload_hash(image))), until, PASSPHRASE
    ).to_xdr()

    other = service.ledger.draft(
        "link",
        [people.wallets[STEEL].public_key, people.keys["ben"].public_key],
        payee=b"x" * 32,
        address=people.wallets[STEEL].public_key,
    )
    for wrong in (b"rubbish", other["entries"][people.wallets[STEEL].public_key].encode()):
        with pytest.raises(LedgerRefused):
            ledger.add_signature(
                {"signers": [wallet], "entries": {wallet: request["entry"]}, "signed": []}, wallet, wrong
            )
    service.supplier_signed(token, request["id"], wallet, signed.encode())
    people.signs("carla", "link", OTHER)
    file_id = people.pay_file(pain([(OTHER, "New BV", "12.00", "N-1")], msg="M9"))
    assert people.states(file_id) == [("paid", None)] and Address(wallet).address == linked(people, OTHER)
    assert ledger.view(ledger.state["token"], "balance", scval.to_address(wallet)) == 1_200 * UNITS_PER_CENT


def test_an_account_in_circles_usdc(tmp_path):
    """BANKFILE_ASSET=USDC: a customer's payment fills the account, and a supplier is paid from it."""
    company = Company("c2", "Us", COMPANY.account, "USD", 100_000, b"u" * 32)
    ledger = SorobanLedger(tmp_path, WASM / "bankfile.wasm", change_wait=5, window=1, asset="USDC")
    people = People(Service(Store(tmp_path / "db"), ledger, company, wait_seconds=75))
    service = people.service
    service.open_account("ben")
    assert (ledger.asset, ledger.balance(), ledger.opening_cents()) == (CIRCLE["USDC"], 0, 0)
    ledger.play_customer(300, "RF8820260042")
    time.sleep(6)
    service.receive()
    assert ledger.balance() == 300
    service._supplier_of(STEEL, "Steel Ltd")
    people.enrol(STEEL)
    usd = pain([(STEEL, "Steel", "2.00", "INV-7")]).replace(b'Ccy="EUR"', b'Ccy="USD"')
    paid = people.pay_file(usd)
    assert people.states(paid) == [("paid", None)] and ledger.balance() == 100
    print("USDC round: contract", ledger.state["contract"], "payment", people.lines(paid)[0]["tx"])
    assert balanced(service, service.make_statement("ana"))[:2] == (0, 100)
