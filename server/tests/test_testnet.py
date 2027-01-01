"""Every kind of request against the real contract on Stellar testnet. Runs only with BANKFILE_TESTNET=1 (some minutes)."""

import json
import os
import shutil
import time
from pathlib import Path

import pytest
from conftest import COMPANY
from helpers import BOLT, OTHER, STEEL, People, coded, pain, sign
from stellar_sdk import Address, Keypair, auth, scval
from stellar_sdk import xdr as X
from test_approver_check import PAGES, browser
from test_payments import balanced

from bankfile.demo.next_company import NextCompany
from bankfile.ledger import LedgerRefused, signed_digest
from bankfile.ledger.soroban import PASSPHRASE, UNITS_PER_CENT, SorobanLedger
from bankfile.ledger.testnet import CIRCLE
from bankfile.service import Company, Problem, Service
from bankfile.store import Store

pytestmark = pytest.mark.skipif(not os.environ.get("BANKFILE_TESTNET"), reason="set BANKFILE_TESTNET=1")
OWN_BOOKS = (COMPANY.account, "EUR", 100_000, b"o" * 32)
THIRD, FOURTH = "NO9386011117947", "GB29NWBK60161331926819"  # a supplier of its own for one test each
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
    service.people.open_account("ben")
    print("contract", service.ledger.state["contract"])
    people.wallets = {}
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service.suppliers.of_account(account, name)
        people.wallets[account] = people.enrol(account)
    return people


def check_as_the_browser_does(people, purpose, subject):
    """The approver's own check, with the real contract asked over the network."""
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    PAGES.update(people.service.ledger.people())
    answer = browser(
        people.service.signing.begin(people.user("ben"), purpose, str(subject)), purpose, people.keys["ben"].public_key
    )
    assert "ok" in answer and answer["ok"]["onNetwork"], answer
    return dict(answer["ok"]["facts"])


def linked(people, account):
    return people.service.ledger.payee(bytes.fromhex(people.service.suppliers.get(account)["payee_hash"]))


def test_batch_repeat_statement_and_deposit(people):
    service = people.service
    first = people.pay_file(pain([(STEEL, "Steel", "250.00", "INV-7"), (BOLT, "Bolt", "730.50", "BOLT/88")]))
    assert people.states(first) == [("paid", None)] * 2
    line = people.lines(first)[1]
    assert (
        service.ledger.find_payment(
            bytes.fromhex(service.suppliers.get(BOLT)["payee_hash"]), bytes.fromhex(line["key"]), 1
        )
        == line["tx"]
    )
    assert balanced(service, service.books.make_statement("ana"))[:2] == (1_000_000, 901_950)
    again = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "100.00", "inv7")], msg="M2"))
    assert people.states(again) == [("held", "repeat")]
    people.signs("ben", "repeat", people.lines(again)[0]["id"])
    batch = service.batches.make("ana", again)
    with pytest.raises(Problem, match="another approver"):
        people.signs("ben", "approve", batch)
    people.signs("carla", "approve", batch)
    assert people.states(again) == [("batched", None)]  # carla vouched for this supplier, so she is not enough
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
    opening, closing, entries = balanced(service, service.books.make_statement("ana"))
    assert (opening, closing) == (901_950, 896_950) and [(a, d) for a, d, _ in entries] == [
        (10_000, "DBIT"),
        (5_000, "CRDT"),
    ]


def test_each_invoice_has_its_own_address_on_the_contract(people):
    """The reference comes back from the address alone, the money is in the contract at once, and the server cannot move it."""
    service, ledger = people.service, people.service.ledger
    before = ledger.balance()
    reference, cents, address = service.receiving.payment_request("RF18539007547034", "123.45")
    tx = ledger.play_customer(cents, address)
    assert ledger.balance() == before + 12_345 and set(ledger._keys) == {"sender", "test_token_issuer"}
    ledger.play_customer(300, service.receiving.payment_request("inv-7", "3")[2])
    time.sleep(6)
    service.receiving.receive()
    service.receiving.receive()  # what was seen is not income again
    found = service.store.all("SELECT * FROM movements WHERE kind='deposit' AND statement_id IS NULL ORDER BY id")
    assert [(m["cents"], m["memo"], m["tx"] == tx) for m in found] == [(12_345, reference, True), (300, "INV-7", False)]
    opening, closing, entries = balanced(service, service.books.make_statement("ana"))
    assert closing - opening == 12_645 and [(a, d) for a, d, _ in entries] == [(12_345, "CRDT"), (300, "CRDT")]


def test_one_payment_of_a_customer_pays_the_invoice_and_the_approved_bills(tmp_path):
    """A company without money approves two bills. Its customer signs once: the invoice and both bills are paid in it."""
    company = Company("c4", "Agency", COMPANY.account, "EUR", 200_000, b"v" * 32)
    ledger = SorobanLedger(tmp_path, WASM / "bankfile.wasm", change_wait=5, window=1, opening=0)
    people = People(Service(Store(tmp_path / "db"), ledger, company, wait_seconds=75))
    service = people.service
    service.people.open_account("ben")
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service.suppliers.of_account(account, name)
        people.enrol(account)
    bills = people.pay_file(pain([(STEEL, "Steel", "500.00", "INV-7"), (BOLT, "Bolt", "300.00", "B-8")]))
    assert people.states(bills) == [("batched", None)] * 2 and ledger.balance() == 0
    along = service.paying.with_customer(1000_00)
    tx = ledger.play_customer(1000_00, service.receiving.payment_request("RF18539007547034", "1000")[2], along)
    print("one payment: contract", ledger.address, "transaction", tx)
    assert ledger.balance() == 200_00
    time.sleep(6)
    service.recover()
    assert [(line["state"], line["tx"]) for line in people.lines(bills)] == [("paid", tx)] * 2
    assert balanced(service, service.books.make_statement("ana"))[:2] == (0, 200_00)


def test_a_joined_line_uses_up_every_invoice(people):
    service = people.service
    first = people.pay_file(pain([(STEEL, "Steel", "110.00", "G-1 - G-2")], msg="G1"))
    assert people.states(first) == [("paid", None)]
    alone = service.files.upload(
        "ana", "g.xml", pain([(STEEL, "Steel", "60.00", "G-1"), (STEEL, "Steel", "20.00", "G-2 - G-3")], msg="G2")
    )
    assert people.states(alone) == [("held", "repeat"), ("held", "many")]
    line = service.batches.lines(service.store.one("SELECT MAX(id) AS id FROM batches")["id"]).popitem()[1]
    with pytest.raises(LedgerRefused) as refused:  # the contract itself refuses the line a second time
        service.ledger.prepare_pay(service.ledger.batch_root([line]), [line], [line])
    assert refused.value.name in ("AlreadyPaid", "OverBatchTotal")


def test_who_linked_a_supplier_cannot_pay_it_alone(people):
    service, ledger = people.service, people.service.ledger
    batch = service.batches.make(
        "ana", service.files.upload("ana", "l.xml", pain([(BOLT, "Bolt", "13.00", "L-1")], msg="L1"))
    )
    people.signs("carla", "approve", batch)
    lines = list(service.batches.lines(batch).values())
    with pytest.raises(LedgerRefused) as refused:  # the contract itself, asked by a server that skips its own check
        ledger.prepare_pay(bytes.fromhex(service.batches.get(batch)["root"]), lines, lines)
    assert refused.value.name == "OnlyLinkerApproved"
    people.signs("ben", "approve", batch)
    assert service.batches.get(batch)["state"] == "done"


def test_cancel_pause_and_resume(people):
    service = people.service
    file_id = service.files.upload("ana", "c.xml", pain([(STEEL, "Steel", "1500.00", "INV-20")], msg="M3"))
    batch = service.batches.make("ana", file_id)
    people.signs("ben", "approve", batch)
    people.signs("carla", "cancel", batch)
    assert people.states(file_id) == [("ready", None)]
    people.signs("ben", "pause")
    assert service.ledger.paused()
    with pytest.raises(Problem, match="paused"):
        people.signs("ben", "approve", service.batches.make("ana", file_id))
    people.signs("ben", "resume")
    with pytest.raises(Problem, match="different approver"):
        people.signs("ben", "resume")
    people.signs("carla", "resume")
    for name in ("ben", "carla"):
        people.signs(name, "approve", service.store.one("SELECT MAX(id) AS id FROM batches")["id"])
    assert people.states(file_id) == [("paid", None)]


def test_address_change_with_the_old_wallet_and_without_it(people):
    service, old, new, third = people.service, people.wallets[BOLT], Keypair.random(), Keypair.random()
    people.supplier_says(BOLT, people.sends_link(BOLT), new, old=old)
    assert linked(people, BOLT) == old.public_key
    time.sleep(12)
    service.recover()
    assert linked(people, BOLT) == new.public_key == service.suppliers.get(BOLT)["address"]

    people.supplier_says(BOLT, people.sends_link(BOLT), third, lost=True)
    assert service.ledger.change(bytes.fromhex(service.suppliers.get(BOLT)["payee_hash"])).new == third.public_key
    people.signs("carla", "cancel_change", BOLT)
    service.recover()
    assert linked(people, BOLT) == new.public_key


def test_an_approver_is_replaced_and_old_approvals_stop_counting(people):
    service, ben, erin = people.service, people.keys["ben"].public_key, people.add("erin")
    file_id = service.files.upload("ana", "d.xml", pain([(STEEL, "Steel", "1700.00", "INV-30")], msg="D1"))
    batch, change = service.batches.make("ana", file_id), f"{ben}>{erin}>{people.pages['erin'].public_key}"
    check_as_the_browser_does(people, "approve", batch)
    people.signs("ben", "approve", batch)
    facts = check_as_the_browser_does(people, "approver_request", change)
    assert facts["Leaves"].startswith(ben) and facts["Joins"].startswith(erin)
    assert (
        check_as_the_browser_does(people, "approver_request", f">{erin}>{people.pages['erin'].public_key}")["Leaves"]
        == "nobody"
    )
    for name in ("ben", "carla"):
        people.signs(name, "approver_request", change)
    time.sleep(12)
    people.signs("erin", "approver_apply", change)
    assert set(service.ledger.approvers()) == {people.keys["carla"].public_key, erin}
    people.signs("carla", "approve", batch)
    assert people.states(file_id) == [("batched", None)]  # ben's approval no longer counts
    people.signs("erin", "approve", batch)
    assert people.states(file_id) == [("paid", None)]
    people.keys["ben"], people.pages["ben"] = (
        people.keys["erin"],
        people.pages["erin"],
    )  # the tests below let "ben" sign
    service.store.run("DELETE FROM users WHERE name='erin'")
    service.store.run("UPDATE users SET address=?, page=? WHERE name='ben'", erin, people.pages["ben"].public_key)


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
    service.suppliers.of_account(OTHER, "New BV")
    token = people.sends_link(OTHER)
    code = coded(service, people.codes[token], OTHER, wallet)
    request = service.supplier_page.next(token, wallet, code)
    assert request["purpose"] == "link" and request["entry"]
    entry = X.SorobanAuthorizationEntry.from_xdr(request["entry"])
    until = auth._get_address_credentials(entry.credentials).signature_expiration_ledger.uint32
    signed = auth.authorize_entry(
        entry, lambda image: scval.to_bytes(owner.sign(auth.authorization_payload_hash(image))), until, PASSPHRASE
    ).to_xdr()

    steel = people.wallets[STEEL].public_key
    payee = bytes.fromhex(service.suppliers.get(STEEL)["payee_hash"])
    other = ledger.draft("request_change", [steel], payee=payee, new=people.wallets[BOLT].public_key)
    for wrong in (b"rubbish", other["entries"][steel].encode()):
        with pytest.raises(LedgerRefused):
            ledger.add_signature(
                {"signers": [wallet], "entries": {wallet: request["entry"]}, "signed": []}, wallet, wrong
            )
    service.supplier_page.signed(token, request["id"], wallet, signed.encode())
    file_id = people.pay_file(pain([(OTHER, "New BV", "12.00", "N-1")], msg="M9"))
    assert people.states(file_id) == [("paid", None)] and Address(wallet).address == linked(people, OTHER)
    assert ledger.view(ledger.state["token"], "balance", scval.to_address(wallet)) == 1_200 * UNITS_PER_CENT


def test_an_account_in_circles_usdc(tmp_path):
    """BANKFILE_ASSET=USDC: a customer's payment fills the account, and a supplier is paid from it."""
    company = Company("c2", "Us", COMPANY.account, "USD", 100_000, b"u" * 32)
    ledger = SorobanLedger(tmp_path, WASM / "bankfile.wasm", change_wait=5, window=1, asset="USDC")
    people = People(Service(Store(tmp_path / "db"), ledger, company, wait_seconds=75))
    service = people.service
    service.people.open_account("ben")
    assert (ledger.asset, ledger.balance(), ledger.opening_cents()) == (CIRCLE["USDC"], 0, 0)
    ledger.play_customer(300, service.receiving.payment_request("RF8820260042", "3")[2])
    time.sleep(6)
    service.receiving.receive()
    assert ledger.balance() == 300
    service.suppliers.of_account(STEEL, "Steel Ltd")
    people.enrol(STEEL)
    usd = pain([(STEEL, "Steel", "2.00", "INV-7")]).replace(b'Ccy="EUR"', b'Ccy="USD"')
    paid = people.pay_file(usd)
    assert people.states(paid) == [("paid", None)] and ledger.balance() == 100
    print("USDC round: contract", ledger.state["contract"], "payment", people.lines(paid)[0]["tx"])
    assert balanced(service, service.books.make_statement("ana"))[:2] == (0, 100)


def signs(ledger, operation, key):
    said = key.sign(signed_digest(ledger.payload(operation, key.public_key)))
    return ledger.add_signature(operation, key.public_key, said)


def test_the_company_after_the_next_one_is_paid_in_the_same_transaction(people):
    """Our supplier pays Ore's contract with a part, and Ore's own supplier gets its money when that part comes. When
    the next company cancelled, ours pays as always."""
    service, ledger, ours, mine = people.service, people.service.ledger, Keypair.random(), Keypair.random()
    service.suppliers.of_account(THIRD, "Next AS")
    token = people.sends_link(THIRD, by="carla")
    people.supplier_says(THIRD, token, ours)
    for who in ("ben", "carla"):
        people.signs(who, "allow", f"{THIRD}|100000")
    ore = NextCompany(ledger)
    company = ore.open()
    ledger._confirmed(ledger.prepare(signs(ledger, ledger.draft("accept_token", [], address=mine.public_key), mine)))
    asked = ore.ask(mine.public_key)
    ore.linked(asked, mine.public_key, mine.sign(signed_digest(ore.ledger.payload(asked, mine.public_key))))
    # (what our bill pays, whether the next company cancels its own bill, what the three get)
    for amount, cancels, expected in (("90.00", False, [3000, 2000, 4000]), ("120.00", True, [6000, 6000, 0])):
        hour = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 120)).encode()
        file = pain([(THIRD, "Next AS", amount, f"N-{amount}")], msg=amount, version="09")
        file_id = people.pay_file(file.replace(b"<Dt>2026-01-02</Dt>", b"<DtTm>%s</DtTm>" % hour))
        line = people.lines(file_id)[0]
        due = next(iter(service.batches.lines(line["batch_id"]).values())).due
        request = service.supplier_page.about_bill(token, line["id"], 60_00, company)
        service.supplier_page.signed_bill(token, request["id"], ours.public_key, sign(ours, request))
        follows = ore.approve(mine.public_key, 40_00, due)
        for contract, asks in ((ledger.state["token"], "has a part"), (company, "this contract and this coin")):
            with pytest.raises(Problem, match=asks):  # a stranger, or a list that nobody can read
                service.supplier_page.follow(line["key"], contract, "00", follows["lines"])
        with pytest.raises(LedgerRefused, match="this contract and this coin"):  # the code of another contract
            ledger.follow(bytes(32), ledger.state["token"], follows["batch"], follows["lines"])
        service.supplier_page.follow(line["key"], company, follows["batch"], follows["lines"])
        if cancels:
            ore.cancel()
        three = (ours.public_key, company, mine.public_key)
        before = [ledger.holds(who) for who in three]
        while people.states(file_id) != [("paid", None)]:
            time.sleep(3)
            service.recover()
        assert [ledger.holds(who) - had for who, had in zip(three, before, strict=True)] == expected
        assert (ore.paid_in() == people.lines(file_id)[0]["tx"]) is not cancels


def test_a_second_company_sends_its_own_approved_bills_along(people, tmp_path):
    """What its page hands to ours (web/src/pages/file.tsx): its supplier is paid in our payment, and both books say so."""
    ours, steel = people.service, Keypair.random()
    ours.ledger._key("sender")
    (tmp_path / "server-keys.json").write_bytes(ours.ledger.key_file.read_bytes())  # one fee account for the test
    same = {k: ours.ledger.state[k] for k in ("wasm_hash", "token", "asset")}
    (tmp_path / "stellar.json").write_text(json.dumps(same))
    ledger = SorobanLedger(tmp_path, ours.ledger.wasm, change_wait=5, window=1, opening=0)
    ore = People(Service(Store(tmp_path / "db"), ledger, Company("c3", "Ore Ltd", *OWN_BOOKS), wait_seconds=75))
    ore.service.people.open_account("ben")
    ore.service.suppliers.of_account(BOLT, "Mine Co")
    mine = ore.enrol(BOLT)
    ours.suppliers.of_account(FOURTH, "Fourth Ltd")
    token = people.sends_link(FOURTH, by="carla")
    people.supplier_says(FOURTH, token, steel)
    for who in ("ben", "carla"):
        people.signs(who, "allow", f"{FOURTH}|100000")
    hour = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 120)).encode()
    day = b"<Dt>2026-01-02</Dt>", b"<DtTm>%s</DtTm>" % hour
    bill = people.pay_file(pain([(FOURTH, "Fourth Ltd", "90.00", "ALONG-1")], msg="ALONG", version="09").replace(*day))
    own = ore.service.files.upload("ana", "o.xml", pain([(BOLT, "Mine", "40.00", "O-1")], version="09").replace(*day))
    batch = ore.service.batches.make("ana", own)
    with pytest.raises(Problem, match="Only approved bills"):
        ore.service.paying.to_follow(batch)
    ore.signs("ben", "approve", batch)
    line = people.lines(bill)[0]
    request = ours.supplier_page.about_bill(token, line["id"], 60_00, ledger.address)
    ours.supplier_page.signed_bill(token, request["id"], steel.public_key, sign(steel, request))
    along = ore.service.paying.to_follow(batch)
    assert along["cents"] == 40_00
    assert along["due"] == ours.batches.lines(line["batch_id"])[line["id"]].due
    ours.supplier_page.follow(line["key"], ledger.address, along["batch"], along["lines"])
    while people.states(bill) != [("paid", None)]:
        time.sleep(3)
        ours.recover()
    assert (ledger.holds(ledger.address), ledger.holds(mine.public_key)) == (20_00, 40_00)
    ore.service.recover()
    assert ore.states(own) == [("paid", None)] and ore.lines(own)[0]["tx"] == people.lines(bill)[0]["tx"]


def test_a_contract_in_the_payment_cannot_use_the_servers_own_signature(people):
    """The token asks for the server's signature before it lets another take its money: with `unasked` nothing is sent."""
    ledger = people.service.ledger
    me = ledger._key("sender")
    allow = [scval.to_address(me.public_key), scval.to_address(ledger.address), scval.to_int128(0), scval.to_uint32(0)]
    call = ledger._invoke("approve", allow, contract=ledger.state["token"])
    with pytest.raises(LedgerRefused, match="does not need"):
        ledger._sign(me, call, ours=False, unasked=True)
