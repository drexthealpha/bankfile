"""Passkey wallets of suppliers and approvers: the limit without a backup, private links, and what the company pays for. No network."""

import itertools

import pytest
from conftest import COMPANY
from helpers import BOLT, STEEL, People, pain
from stellar_sdk import Address, Keypair, StrKey, scval
from stellar_sdk import xdr as X

from bankfile.__main__ import check_name
from bankfile.ledger import Prepared, Receipt
from bankfile.ledger.passkeys import KEY_VERIFIER, PASSKEY_VERIFIER, WALLET_CODE
from bankfile.ledger.practice import PracticeLedger
from bankfile.ledger.testnet import CIRCLE, LUMEN
from bankfile.service import Problem, Service
from bankfile.store import Store

WALLET, OTHER_WALLET, TOKEN, CONTRACT = (StrKey.encode_contract(bytes([n]) * 32) for n in (1, 2, 3, 4))


class Network(PracticeLedger):
    """The practice ledger with a stand-in for the calls that suppliers sign and the company pays."""

    passkeys, state = True, {"token": TOKEN, "contract": CONTRACT, "asset": CIRCLE["USDC"]}
    answer, made, numbers = "done", WALLET, itertools.count()

    def company_addresses(self):
        return {*self.approvers(), CONTRACT}

    def prepare_sponsored(self, func, entries):
        return Prepared(f"sponsored-{next(self.numbers)}", "", 0)

    def send(self, prepared):
        if not prepared.tx.startswith("sponsored"):
            super().send(prepared)

    def outcome(self, prepared):
        return self.answer if prepared.tx.startswith("sponsored") else super().outcome(prepared)

    def receipt(self, tx):
        return Receipt(scval.to_address(self.made), 7)

    def charged(self, tx):
        return LUMEN


@pytest.fixture
def office(tmp_path):
    service = Service(Store(tmp_path / "db"), Network(tmp_path / "ledger", change_wait=1), COMPANY, wait_seconds=0)
    people = People(service)
    service.people.open_account("ben")
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service.suppliers.of_account(account, name)
    return people


def call(contract, name, *arguments):
    return X.HostFunction(
        X.HostFunctionType.HOST_FUNCTION_TYPE_INVOKE_CONTRACT,
        invoke_contract=X.InvokeContractArgs(
            Address(contract).to_xdr_sc_address(), scval.to_symbol(name).sym, list(arguments)
        ),
    ).to_xdr()


def new_wallet(passkey=b"passkey-1", code=WALLET_CODE, extra=()):
    key = scval.to_vec(
        [scval.to_symbol("External"), scval.to_address(PASSKEY_VERIFIER), scval.to_bytes(b"\4" * 65 + passkey)]
    )
    return X.HostFunction(
        X.HostFunctionType.HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2,
        create_contract_v2=X.CreateContractArgsV2(
            X.ContractIDPreimage(
                X.ContractIDPreimageType.CONTRACT_ID_PREIMAGE_FROM_ADDRESS,
                from_address=X.ContractIDPreimageFromAddress(
                    Address(Keypair.random().public_key).to_xdr_sc_address(), X.Uint256(bytes(32))
                ),
            ),
            X.ContractExecutable(
                X.ContractExecutableType.CONTRACT_EXECUTABLE_WASM, wasm_hash=X.Hash(bytes.fromhex(code))
            ),
            [scval.to_vec([key, *extra]), scval.to_map({})],
        ),
    ).to_xdr()


def linked_wallet(people, account=STEEL):
    """A supplier with a passkey wallet and no backup. The link itself is written straight into the ledger's file."""
    service = people.service
    token = people.sends_link(account)
    service.wallets.pay_fee(new_wallet(account.encode()), [], token)
    service.ledger.db.execute(
        "INSERT INTO payee(hash, address, linked_by) VALUES(?,?,?)",
        (service.suppliers.get(account)["payee_hash"], service.ledger.made, people.pages["dora"].public_key),
    )
    service.ledger._set("token:" + service.ledger.made, True)
    service.judging.check_lines()


def test_without_a_backup_a_supplier_is_paid_only_up_to_the_limit(office):
    service = office.service
    linked_wallet(office)
    first = service.files.upload(
        "ana",
        "a.xml",
        pain(
            [
                (STEEL, "Steel Ltd", "60.00", "INV-1"),
                (STEEL, "Steel Ltd", "40.00", "INV-2"),
                (STEEL, "Steel Ltd", "0.01", "INV-3"),
            ],
            msg="A",
        ),
    )
    assert office.states(first) == [
        ("ready", None),
        ("ready", None),
        ("held", "backup"),
    ]  # 100.00 together, not one cent more
    office.signs("ben", "approve", service.batches.make("ana", first))
    assert office.states(first) == [("paid", None), ("paid", None), ("held", "backup")]
    reason = office.lines(first)[2]["reason"]
    assert (
        "has no backup" in reason
        and "at most 100.00" in reason
        and "holds 100.00 now" in reason
        and "add a backup" in reason
    )
    with pytest.raises(Problem, match="No line of this file is ready"):
        service.batches.make("ana", first)
    service.ledger._set("backup:" + WALLET, True)  # the supplier adds a backup: the line is released by itself
    service.recover()
    assert office.states(first)[2] == ("ready", None)


def test_the_limit_does_not_touch_other_suppliers(office):
    linked_wallet(office)
    office.enrol(BOLT)
    paid = office.pay_file(pain([(BOLT, "Bolt SA", "900.00", "B-1")]))
    assert office.states(paid) == [("paid", None)]


def test_the_bank_step_is_offered_only_for_circles_own_coin(office):
    wallets = office.service.wallets
    assert wallets.settings()["bank"] == "testanchor.stellar.org"
    for asset in (
        f"USDC:{'G' * 56}",
        CIRCLE["EURC"],
    ):  # a coin that only has the same name, and one the service does not take
        wallets.ledger.state = Network.state | {"asset": asset}
        assert wallets.settings()["bank"] == ""


def test_a_link_makes_one_wallet_and_a_crash_does_not_lose_it(office):
    service, wallets = office.service, office.service.wallets
    token = office.sends_link(STEEL)
    assert wallets.for_invite(token)["step"] == "create"
    service.ledger.answer = "unknown"  # sent, but no answer came
    with pytest.raises(Problem, match="did not confirm"):
        wallets.pay_fee(new_wallet(), [], token)
    assert wallets.for_invite(token)["step"] == "making"
    service.ledger.answer = "done"
    shown = wallets.for_invite(token)
    assert (shown["step"], shown["wallet"], shown["supplier"]) == ("link", WALLET, "Steel Ltd")
    with pytest.raises(Problem, match="does not pay for this call"):
        wallets.pay_fee(new_wallet(b"passkey-2"), [], token)


def test_a_wallet_that_never_reached_the_network_frees_the_link(office):
    service, wallets = office.service, office.service.wallets
    token = office.sends_link(STEEL)
    service.ledger.answer = "dead"
    with pytest.raises(Problem):
        wallets.pay_fee(new_wallet(), [], token)
    assert wallets.for_invite(token)["step"] == "create"
    service.ledger.answer = "done"
    assert wallets.pay_fee(new_wallet(b"passkey-2"), [], token)
    assert wallets.for_invite(token)["wallet"] == WALLET
    assert [f["what"] for f in service.store.all("SELECT what FROM fees WHERE wallet=?", WALLET)] == [
        "wallet"
    ]  # counted once


def test_a_new_link_ends_the_old_one_and_a_used_link_says_so(office):
    service = office.service
    old, new = (office.sends_link(STEEL) for _ in range(2))
    with pytest.raises(Problem, match="no longer valid"):
        service.wallets.for_invite(old)
    service.wallets.pay_fee(new_wallet(), [], new)
    service.suppliers.use_invite(new, service.suppliers.get(STEEL), "signed")
    with pytest.raises(Problem, match="has been used"):
        service.wallets.for_invite(new)


def test_the_company_pays_only_for_the_short_list(office):
    wallets = office.service.wallets
    linked_wallet(office)
    boss, thief = office.keys["ben"], scval.to_address(Keypair.random().public_key)
    mine, amount = scval.to_address(WALLET), scval.to_int128(1)

    def rule(signer):
        return call(WALLET, "add_context_rule", scval.to_vec([signer]))

    refused = {
        call(TOKEN, "transfer", scval.to_address(boss.public_key), thief, amount): "does not pay",
        call(OTHER_WALLET, "transfer", mine, thief, amount): "does not pay",
        call(CONTRACT, "pause", scval.to_address(boss.public_key)): "does not pay",
        rule(scval.to_address(boss.public_key)): "must never",
        rule(
            scval.to_vec(
                [scval.to_symbol("External"), scval.to_address(KEY_VERIFIER), scval.to_bytes(boss.raw_public_key())]
            )
        ): "must never",
        "rubbish": "not readable",
    }
    for func, words in refused.items():
        with pytest.raises(Problem, match=words):
            wallets.pay_fee(func, [])
    token = office.sends_link(BOLT)
    for func in (new_wallet(code="00" * 32), new_wallet(extra=[thief])):
        with pytest.raises(Problem, match="known kind"):
            wallets.pay_fee(func, [], token)
    for _ in range(19):  # making the wallet was the first of 20
        wallets.pay_fee(call(TOKEN, "transfer", mine, thief, amount), [])
    with pytest.raises(Problem, match="free calls"):
        wallets.pay_fee(call(TOKEN, "transfer", mine, thief, amount), [])


def test_a_new_site_name_is_refused_while_wallets_depend_on_the_old(office, monkeypatch):
    store = office.service.store
    check_name(store, "https://old.example")
    check_name(store, "https://new.example")  # nobody has a wallet yet
    linked_wallet(office)
    check_name(store, "https://new.example/")
    with pytest.raises(SystemExit, match="1 supplier wallets were made at new.example"):
        check_name(store, "http://localhost")
    monkeypatch.setenv("BANKFILE_ACCEPT_NEW_NAME", "1")
    check_name(store, "http://localhost")


def test_an_approver_without_a_wallet_gets_one_wallet_of_the_known_kind(office):
    wallets, transfer = office.service.wallets, call(TOKEN, "transfer", scval.to_address(WALLET))
    with pytest.raises(Problem, match="have a wallet"):
        wallets.for_approver(office.user("ben"))
    office.service.store.run("UPDATE users SET address=NULL WHERE name='carla'")
    token = wallets.for_approver(office.user("carla"))["relay"].split("/")[-2]
    for func, by in ((new_wallet(), "guessed"), (transfer, token), (new_wallet(code="00" * 32), token)):
        with pytest.raises(Problem, match="Only one new wallet"):
            wallets.make_for_approver(func, [], by)
    assert wallets.make_for_approver(new_wallet(), [], token)
    with pytest.raises(Problem, match="Only one new wallet"):
        wallets.make_for_approver(new_wallet(b"passkey-2"), [], token)
