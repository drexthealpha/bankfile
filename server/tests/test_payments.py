"""The payment core on the practice ledger."""

import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import COMPANY
from helpers import BOLT, OTHER, STEEL, People, approval_alone, coded, pain, sign
from stellar_sdk import Keypair

from bankfile.ledger import LedgerDown
from bankfile.ledger.practice import PracticeLedger
from bankfile.service import Problem, Service
from bankfile.store import Store
from bankfile.web import create_app
from bankfiles import xmlsafe

INV7 = (STEEL, "Steel Ltd", "250.00", "INV-7")
B88 = (BOLT, "Bolt SA", "730.50", "BOLT/88")


def balanced(service, number):
    """Read a statement back as the accounting system does: schema, and opening plus movements is closing."""
    root = xmlsafe.read(service.store.one("SELECT xml FROM statements WHERE id=?", number)["xml"])
    assert xmlsafe.schema_errors(root, "camt.053.001.02") == []
    opening, closing = (round(float(b.findtext("{*}Amt")) * 100) for b in root.iterfind(".//{*}Bal"))
    entries = [
        (round(float(e.findtext("{*}Amt")) * 100), e.findtext("{*}CdtDbtInd"), e.findtext(".//{*}EndToEndId"))
        for e in root.iterfind(".//{*}Ntry")
    ]
    assert opening + sum(a if d == "CRDT" else -a for a, d, _ in entries) == closing
    return opening, closing, entries


def test_pay_a_file_and_get_a_balanced_statement(service, people):
    file_id = people.pay_file(pain([INV7, B88]))
    assert people.states(file_id) == [("paid", None), ("paid", None)]
    assert service.ledger.balance() == 1_000_000 - 98_050
    assert balanced(service, service.books.make_statement("ana")) == (
        1_000_000,
        901_950,
        [(25_000, "DBIT", "M1-1"), (73_050, "DBIT", "M1-2")],
    )
    with pytest.raises(Problem, match="Nothing has moved"):
        service.books.make_statement("ana")
    service.ledger.deposit(5_000)
    assert balanced(service, service.books.make_statement("ana")) == (901_950, 906_950, [(5_000, "CRDT", None)])


def test_a_file_without_a_payment_method_is_refused(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([INV7]).replace(b"<PmtMtd>TRF</PmtMtd>", b""))
    assert "payment method" in service.store.one("SELECT reason FROM files WHERE id=?", file_id)["reason"]


def test_every_kind_of_line(service, people):
    rows = [
        INV7,
        (STEEL, "Steel Ltd", "250.00", "inv/7"),
        (STEEL, "Steel Ltd", "5.00", ""),
        (OTHER, "New BV", "9.00", "N1"),
        ("DE00NOTANIBAN123", "Bad", "1.00", "X"),
        (STEEL, "Steel Ltd", "3.00", "U1", "USD"),
        (STEEL, "Steel Ltd", "0.00", "Z"),
    ]
    file_id = service.files.upload("ana", "a.xml", pain(rows))
    assert people.states(file_id) == [
        ("ready", None),
        ("held", "busy"),
        ("held", "reference"),
        ("held", "supplier"),
        ("refused", None),
        ("refused", None),
        ("refused", None),
    ]
    assert all(line["reason"] for line in people.lines(file_id)[1:])
    report = xmlsafe.read(service.books.status_report(file_id))
    assert xmlsafe.schema_errors(report, "pain.002.001.03") == []
    assert [s.text for s in report.iterfind(".//{*}TxSts")] == ["PDNG"] * 4 + ["RJCT"] * 3
    assert [c.text for c in report.iterfind(".//{*}Rsn/{*}Cd")] == ["AM05", "NARR", "AC01", "AC01", "AM03", "AM01"]


def test_a_future_date_waits(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([INV7], date="2999-01-01"))
    assert people.states(file_id) == [("held", "date")]


def test_refused_file_gets_a_status_report(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([INV7], total="1.00"))
    report = xmlsafe.read(service.books.status_report(file_id))
    assert xmlsafe.schema_errors(report, "pain.002.001.03") == []
    assert report.findtext(".//{*}GrpSts") == "RJCT" and report.findtext(".//{*}Cd") == "AM10"
    other = service.files.upload("ana", "b.xml", pain([INV7], own=OTHER))
    assert "another account" in service.store.one("SELECT reason FROM files WHERE id=?", other)["reason"]


def test_same_file_and_remade_file_do_not_pay_twice(service, people):
    people.pay_file(pain([INV7]))
    with pytest.raises(Problem, match="already uploaded"):
        service.files.upload("ana", "a.xml", pain([INV7]))
    again = service.files.upload("ana", "b.xml", pain([(STEEL, "STEEL", "100.00", "inv7")], msg="M2"))
    assert people.states(again) == [("held", "repeat")]
    with pytest.raises(Problem, match="No line"):
        service.batches.make("ana", again)


def test_a_repeat_needs_two_different_people(service, people):
    people.pay_file(pain([INV7]))
    again = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "100.00", "INV-7")], msg="M2"))
    people.signs("ben", "repeat", people.lines(again)[0]["id"])
    assert people.states(again) == [("ready", None)]
    batch = service.batches.make("ana", again)
    with pytest.raises(Problem, match="another approver"):
        people.signs("ben", "approve", batch)
    people.signs("carla", "approve", batch)
    people.signs("ben", "approve", batch)  # carla linked this supplier, so she is not enough
    line = people.lines(again)[0]
    assert (line["state"], line["seq"]) == ("paid", 2)
    paid = service.ledger.paid(bytes.fromhex(line["key"]))
    assert (paid.total, paid.count) == (35_000, 2)


def test_above_the_limit_two_people_approve(service, people):
    file_id = people.pay_file(pain([(STEEL, "Steel", "1000.01", "BIG-1")]))
    assert people.states(file_id) == [("batched", None)]
    batch = service.store.one("SELECT * FROM batches")
    with pytest.raises(Problem):
        people.signs("ben", "approve", batch["id"])
    people.signs("carla", "approve", batch["id"])
    assert people.states(file_id) == [("paid", None)]


def test_release_and_reject(service, people):
    file_id = service.files.upload(
        "ana", "a.xml", pain([(STEEL, "S", "5.00", ""), (OTHER, "New BV", "9.00", "N1"), INV7])
    )
    one, two, three = people.lines(file_id)
    with pytest.raises(Problem):
        service.releasing.set_references("ana", one["id"], [("--", "")])
    service.releasing.set_references("ana", one["id"], [("S 1", "")])
    people.enrol(OTHER)
    service.releasing.reject("ana", three["id"])
    assert people.states(file_id) == [("ready", None), ("ready", None), ("refused", None)]
    assert "Rejected by ana" in people.lines(file_id)[2]["reason"]
    with pytest.raises(Problem):
        service.releasing.reject("ana", three["id"])


def test_withdraw_cancel_and_expiry_give_lines_back(service, people, monkeypatch):
    file_id = service.files.upload("ana", "a.xml", pain([(STEEL, "Steel", "2000.00", "BIG-1")]))
    service.batches.withdraw("ana", service.batches.make("ana", file_id))
    batch = service.batches.make("ana", file_id)
    people.signs("ben", "approve", batch)
    with pytest.raises(Problem, match="have an approval"):
        service.batches.withdraw("ana", batch)
    people.signs("carla", "cancel", batch)
    assert people.states(file_id) == [("ready", None)]
    monkeypatch.setattr("bankfile.batches.APPROVAL_DAYS", -1)
    batch = service.batches.make("ana", file_id)
    assert service.batches.read(batch)["state"] == "expired"


def test_pause_stops_paying_and_two_people_resume(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([INV7]))
    batch = service.batches.make("ana", file_id)
    with approval_alone(service):
        people.signs("ben", "approve", batch)
    people.signs("carla", "pause")
    service.recover()
    assert (
        people.states(file_id) == [("batched", None)]
        and "paused" in service.store.one("SELECT * FROM batches")["problem"]
    )
    people.signs("ben", "resume")
    with pytest.raises(Problem):
        people.signs("ben", "resume")
    people.signs("carla", "resume")
    service.recover()
    assert people.states(file_id) == [("paid", None)]


def test_one_bad_line_does_not_stop_the_others(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([INV7, B88]))
    batch = service.batches.make("ana", file_id)
    address = service.store.one("SELECT address FROM suppliers WHERE id=?", BOLT)["address"]
    service.ledger.db.execute("DELETE FROM setting WHERE name=?", ("token:" + address,))
    people.signs("ben", "approve", batch)
    assert people.states(file_id) == [("paid", None), ("held", "ledger")]
    service.ledger._do_accept_token({}, "", address)
    service.releasing.try_again("ana", people.lines(file_id)[1]["id"])
    batch = service.batches.make("ana", file_id)
    for name in ("ben", "carla"):  # ben alone has reached the limit for today
        people.signs(name, "approve", batch)
    assert people.states(file_id) == [("paid", None), ("paid", None)]


def test_a_changed_amount_after_approval_is_not_paid(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([INV7]))
    batch = service.batches.make("ana", file_id)
    row = service.store.one("SELECT * FROM batch_lines")
    frozen = json.loads(row["frozen"])
    frozen[3] = 99_999
    service.store.run("UPDATE batch_lines SET frozen=?", json.dumps(frozen))
    people.signs("ben", "approve", batch)
    assert people.states(file_id) == [("held", "ledger")] and service.ledger.balance() == 1_000_000


def test_wrong_signatures_are_refused(service, people):
    batch = service.batches.make("ana", service.files.upload("ana", "a.xml", pain([INV7])))
    request = service.signing.begin(people.user("ben"), "approve", batch)
    with pytest.raises(Problem, match="does not match"):
        service.signing.finish(people.user("ben"), request["id"], sign(Keypair.random(), request), b"")
    with pytest.raises(Problem, match="not asked"):
        service.signing.finish(people.user("carla"), request["id"], sign(people.keys["carla"], request), b"")
    # The wallet's signature alone, as a page from another place gets it, is worth nothing.
    with pytest.raises(Problem, match="does not match"):
        service.signing.finish(people.user("ben"), request["id"], sign(people.keys["ben"], request), bytes(64))
    with pytest.raises(Problem, match="Only an approver"):
        service.signing.begin(people.user("ana"), "approve", batch)


def test_a_used_link_shows_the_supplier_the_paid_bills_with_the_number_in_the_wallet(service, people):
    service.suppliers.of_account(OTHER, "New BV")
    client, token = create_app(service).test_client(), people.sends_link(OTHER)
    people.supplier_says(OTHER, token, Keypair.random())
    assert client.get(f"/api/supplier/{token}").json == {"company": service.company.name, "bills": []}
    paid = people.lines(people.pay_file(pain([(OTHER, "New BV", "250.00", "INV-7")])))[0]
    bill = client.get(f"/api/supplier/{token}").json["bills"][0]
    assert (bill["reference"], bill["cents"]) == ("INV-7", 25_000)
    assert int(bill["number"]) == int.from_bytes(bytes.fromhex(json.loads(paid["keys"])[0])[:8])


def test_supplier_link_works_once_and_only_for_that_supplier(service, people):
    service.suppliers.of_account(OTHER, "New BV")
    old, token = people.sends_link(OTHER), people.sends_link(OTHER)
    assert token not in str([tuple(r) for r in service.store.all("SELECT * FROM invites")])
    with pytest.raises(Problem, match="no longer valid"):
        service.suppliers.invited(old)
    key = Keypair.random()
    code = coded(service, people.codes[token], OTHER, key.public_key)
    for secret in (key.secret, "GABC"):
        with pytest.raises(Problem, match="not a Stellar address"):
            service.supplier_page.next(token, secret, code)
    while (request := service.supplier_page.next(token, key.public_key, code))["purpose"] != "link":
        service.supplier_page.signed(token, request["id"], key.public_key, sign(key, request))
    with pytest.raises(Problem, match="does not match"):
        service.supplier_page.signed(token, request["id"], key.public_key, sign(Keypair.random(), request))
    # Who has the page but not the code in the link, such as this server, chooses nothing.
    with pytest.raises(Problem, match="link that the company sent"):
        service.supplier_page.next(token, key.public_key, coded(service, people.codes[old], OTHER, key.public_key))
    service.supplier_page.signed(token, request["id"], key.public_key, sign(key, request))
    with pytest.raises(Problem, match="has been used"):
        service.supplier_page.next(token, key.public_key, code)
    assert service.ledger.payee(bytes.fromhex(service.suppliers.get(OTHER)["payee_hash"])) == key.public_key


def paid_at(service, account=STEEL):
    return service.ledger.payee(bytes.fromhex(service.suppliers.get(account)["payee_hash"]))


def test_change_of_address_by_the_supplier_waits(service, people):
    old, new = Keypair.random(), Keypair.random()
    payee = service.suppliers.get(STEEL)["payee_hash"]
    service.ledger.db.execute("UPDATE payee SET address=? WHERE hash=?", (old.public_key, payee))
    service.store.run("UPDATE suppliers SET address=? WHERE id=?", old.public_key, STEEL)
    service.ledger.change_wait = 60
    people.supplier_says(STEEL, people.sends_link(STEEL), new, old=old)
    service.supplier_page.finish_changes()
    assert paid_at(service) == old.public_key == service.suppliers.get(STEEL)["address"]
    service.ledger.db.execute("UPDATE payee SET ready=?", (int(time.time()),))  # the minute is over
    service.recover()
    assert paid_at(service) == service.suppliers.get(STEEL)["address"] == new.public_key


def test_a_supplier_that_lost_its_wallet_waits_and_can_be_stopped(service, people):
    new, payee = Keypair.random(), bytes.fromhex(service.suppliers.get(STEEL)["payee_hash"])
    before = paid_at(service)
    people.supplier_says(STEEL, people.sends_link(STEEL), new, lost=True)
    change = service.ledger.change(payee)
    assert (change.new, change.by) == (new.public_key, people.pages["dora"].public_key) and paid_at(service) == before
    people.signs("ben", "cancel_change", STEEL)
    assert service.ledger.change(payee) is None


def test_a_second_bank_account_keeps_the_payment_key(service, people):
    people.pay_file(pain([INV7]))
    again = service.files.upload("ana", "b.xml", pain([(OTHER, "Steel Ltd", "250.00", "INV-7")], msg="M2"))
    service.supplier_page.attach_account("ben", OTHER, STEEL)
    assert people.states(again) == [("held", "repeat")]


# ---- one line, several invoices ----

ONE, BOTH = (STEEL, "Steel", "60.00", "INV-1"), (STEEL, "Steel", "100.00", "INV-1 INV-2")


def test_a_clean_list_is_paid_as_one_line_with_a_key_for_each_invoice(service, people):
    first = service.files.upload("ana", "a.xml", pain([(STEEL, "Steel", "100.00", "G-1 - G-2")]))
    assert people.states(first) == [("ready", None)]
    people.signs("ben", "approve", service.batches.make("ana", first))
    line = people.lines(first)[0]
    assert line["state"] == "paid" and len(json.loads(line["keys"])) == 2 and service.ledger.balance() == 990_000
    alone = service.files.upload(
        "ana", "b.xml", pain([(STEEL, "Steel", "60.00", "G-1"), (STEEL, "Steel", "40.00", "G/2")], msg="M2")
    )
    assert (
        people.states(alone) == [("held", "repeat")] * 2 and "together with 1 other" in people.lines(alone)[0]["reason"]
    )
    other = service.files.upload("ana", "c.xml", pain([(STEEL, "Steel", "70.00", "G-2; G-3")], msg="M3"))
    assert people.states(other) == [("held", "many")] and "G-2 was already paid" in people.lines(other)[0]["reason"]
    service.releasing.set_references("ana", people.lines(other)[0]["id"], [("G-2", "40.00"), ("G-3", "30.00")])
    assert people.states(other) == [("held", "repeat"), ("ready", None)]


def test_a_list_and_one_of_its_invoices_waiting_together(service, people):
    file_id = service.files.upload(
        "ana", "a.xml", pain([(STEEL, "Steel", "60.00", "G-1"), (STEEL, "Steel", "100.00", "G-1 - G-2")])
    )
    assert people.states(file_id) == [("ready", None), ("held", "busy")] and "G-1" in people.lines(file_id)[1]["reason"]


def test_lost_records_of_a_list_come_back_from_the_ledger(service, people, tmp_path):
    data = pain([(STEEL, "Steel", "100.00", "G-1 - G-2")])
    people.pay_file(data)
    fresh = Service(Store(tmp_path / "new.db"), service.ledger, COMPANY, wait_seconds=2)
    fresh.files.upload("ana", "a.xml", data)
    assert balanced(fresh, fresh.books.make_statement("ana"))[2] == [(10_000, "DBIT", "M1-1")]


@pytest.mark.parametrize("text", ["G-1 - G-2", "  Order  INV/2026  -  77/B "])
def test_the_statement_returns_the_text_unchanged(service, people, text):
    file_id = service.files.upload("ana", "a.xml", pain([(STEEL, "Steel", "10.00", text)]))
    if people.states(file_id) != [("ready", None)]:
        service.releasing.set_references("ana", people.lines(file_id)[0]["id"], [("77/B", "")])
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    root = xmlsafe.read(
        service.store.one("SELECT xml FROM statements WHERE id=?", service.books.make_statement("ana"))["xml"]
    )
    assert [u.text for u in root.iterfind(".//{*}Ustrd")] == [text]


def test_structured_references_return_in_their_own_fields(service, people):
    two = (
        b"<RmtInf><Strd><RfrdDocInf><Nb>A1</Nb></RfrdDocInf><RfrdDocInf><Nb>A2</Nb></RfrdDocInf>"
        b"<CdtrRefInf><Ref>RF18539007547034</Ref></CdtrRefInf></Strd></RmtInf>"
    )
    people.pay_file(pain([(STEEL, "Steel", "10.00", "X")]).replace(b"<RmtInf><Ustrd>X</Ustrd></RmtInf>", two))
    root = xmlsafe.read(
        service.store.one("SELECT xml FROM statements WHERE id=?", service.books.make_statement("ana"))["xml"]
    )
    assert [n.text for n in root.iterfind(".//{*}Nb")] == ["A1", "A2"] and root.findtext(
        ".//{*}Ref"
    ) == "RF18539007547034"


def test_a_statement_id_is_never_used_for_other_content(service, people, tmp_path):
    def statement_id(s, number):
        return xmlsafe.read(s.store.one("SELECT xml FROM statements WHERE id=?", number)["xml"]).findtext(
            ".//{*}Stmt/{*}Id"
        )

    first, second = pain([INV7]), pain([B88], msg="M2")
    people.pay_file(first)
    old = statement_id(service, service.books.make_statement("ana"))
    people.pay_file(second)
    fresh = Service(Store(tmp_path / "new.db"), service.ledger, COMPANY, wait_seconds=2)
    for data in (first, second):
        fresh.files.upload("ana", "a.xml", data)
    assert statement_id(fresh, fresh.books.make_statement("ana")) != old and len(old) <= 35


def test_two_invoices_then_one_of_them_alone(service, people):
    first = service.files.upload("ana", "a.xml", pain([BOTH]))
    assert people.states(first) == [("held", "many")]
    line = people.lines(first)[0]["id"]
    for parts in (
        [("INV-1", "60.00"), ("INV-2", "39.99")],
        [("INV-1", "60"), ("inv1", "40")],
        [("INV-1, INV-2", "")],
        [("INV-1", "100.00"), ("INV-2", "0")],
        [("INV-1", "60.00"), ("INV-2", "")],
        [],
    ):
        with pytest.raises(Problem):
            service.releasing.set_references("ana", line, parts)
    service.releasing.set_references("ana", line, [("INV-1", "60.00"), ("INV-2", "40.00"), ("", "")])
    assert [(x["part"], x["reference"], x["cents"], x["state"]) for x in people.lines(first)] == [
        (1, "INV-1", 6_000, "ready"),
        (2, "INV-2", 4_000, "ready"),
    ]
    people.signs("ben", "approve", service.batches.make("ana", first))
    second = service.files.upload("ana", "b.xml", pain([ONE, (STEEL, "Steel", "40.00", "INV-2")], msg="M2"))
    assert people.states(second) == [("held", "repeat")] * 2
    report = xmlsafe.read(service.books.status_report(first))
    assert [s.text for s in report.iterfind(".//{*}TxSts")] == ["ACSC"]
    assert balanced(service, service.books.make_statement("ana"))[2] == [
        (6_000, "DBIT", "M1-1"),
        (4_000, "DBIT", "M1-1"),
    ]


@pytest.mark.parametrize("text", ["INV-1 INV-2", "INV-1/INV-2", "INV-1+INV-2", "INV-1 - INV-2"])
def test_one_invoice_then_both(service, people, text):
    people.pay_file(pain([ONE]))
    second = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "100.00", text)], msg="M2"))
    line = people.lines(second)[0]
    assert (line["state"], line["hold"]) == ("held", "many") and "INV-1" in line["reason"] and "paid" in line["reason"]
    service.releasing.set_references("ana", line["id"], [("INV-1", "60.00"), ("INV-2", "40.00")])
    assert people.states(second) == [("held", "repeat"), ("ready", None)]


def test_harmless_text_waits_only_for_a_number(service, people):
    people.pay_file(pain([ONE]))
    file_id = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "900.00", "Office rent December")], msg="M2"))
    line = people.lines(file_id)[0]
    assert line["hold"] == "unclear" and "contains" not in line["reason"]
    service.releasing.set_references("ana", line["id"], [("Rent 2026-12", "")])
    assert people.states(file_id) == [("ready", None)]


def test_a_shared_number_needs_an_approver_in_both_directions(service, people):
    people.pay_file(pain([(STEEL, "Steel", "10.00", "88")]))
    long = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "11.00", "BOLT/88")], msg="M2"))
    assert people.states(long) == [("held", "doubt")]
    with pytest.raises(Problem):
        service.releasing.clear_doubt(people.user("ana"), people.lines(long)[0]["id"], "asked the supplier")
    for name in ("carla", "ben"):  # the number was paid, so one person alone cannot say that this is another invoice
        service.releasing.clear_doubt(people.user(name), people.lines(long)[0]["id"], "asked the supplier")
    people.signs("ben", "approve", service.batches.make("ana", long))
    # A line that named two numbers was paid under one of them. The other number alone must not pass unseen.
    double = service.files.upload("ana", "c.xml", pain([(STEEL, "Steel", "12.00", "SI-5 for RE77")], msg="M3"))
    service.releasing.set_references("ana", people.lines(double)[0]["id"], [("RE77", "")])
    people.signs("ben", "approve", service.batches.make("ana", double))
    alone = service.files.upload("ana", "d.xml", pain([(STEEL, "Steel", "13.00", "SI-5")], msg="M4"))
    assert people.states(alone) == [("held", "doubt")]
    other = service.files.upload("ana", "e.xml", pain([(BOLT, "Bolt", "13.00", "SI-5")], msg="M5"))
    assert people.states(other) == [("ready", None)]  # another supplier


def test_a_hidden_paid_reference_is_found_on_the_ledger_when_records_are_lost(service, people, tmp_path):
    people.pay_file(pain([(STEEL, "Steel", "10.00", "88")]))
    fresh = Service(Store(tmp_path / "new.db"), service.ledger, COMPANY, wait_seconds=2)
    file_id = fresh.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "10.00", "BOLT/88")], msg="M2"))
    assert fresh.store.one("SELECT hold FROM lines WHERE file_id=?", file_id)["hold"] == "doubt"


# ---- same supplier, same amount, other reference ----


def paid_days_ago(service, days):
    service.store.run("UPDATE movements SET at=datetime('now', ?)", f"-{days} days")


def test_same_amount_with_another_reference_is_held_for_90_days(service, people):
    people.pay_file(pain([(STEEL, "Steel", "60.00", "INV-1")]))
    paid_days_ago(service, 89)
    day = service.store.one("SELECT at FROM movements")["at"][:10]
    file_id = service.files.upload(
        "ana",
        "b.xml",
        pain(
            [(STEEL, "Steel", "60.00", "X-99"), (BOLT, "Bolt", "60.00", "X-99"), (STEEL, "Steel", "60.01", "X-98")],
            msg="M2",
        ),
    )
    assert people.states(file_id) == [("held", "doubt"), ("ready", None), ("ready", None)]
    assert people.lines(file_id)[0]["reason"].startswith(f"Possible repeat of INV-1, paid {day}.")
    paid_days_ago(service, 91)
    service.judging.check_lines(file_id)
    assert people.states(file_id)[0] == ("ready", None)


def test_only_an_approver_with_a_reason_releases_a_possible_repeat(service, people):
    people.pay_file(pain([(STEEL, "Steel", "60.00", "INV-1")]))
    file_id = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "60.00", "X-99")], msg="M2"))
    line = people.lines(file_id)[0]["id"]
    for name, reason in (("ana", "second delivery"), ("ben", "  ")):
        with pytest.raises(Problem):
            service.releasing.clear_doubt(people.user(name), line, reason)
    service.releasing.clear_doubt(people.user("ben"), line, "second delivery")
    assert people.states(file_id) == [("ready", None)]
    assert any("second delivery" in r["what"] and r["who"] == "ben" for r in service.store.all("SELECT * FROM log"))
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    third = service.files.upload("ana", "c.xml", pain([(STEEL, "Steel", "60.00", "X-100")], msg="M3"))
    assert people.states(third) == [("held", "doubt")]  # one release is for one line


@pytest.mark.parametrize(
    ("name", "amount", "number", "held"),
    [
        ("Steel Ltd", "250.00", "7", True),  # only the end of the number
        ("Steel Ltd", "250.00", "INV-7", True),  # a thief changed the bank account
        ("STEEL LTD.", "990.00", "Invoice no. inv-7", True),  # and the amount, and how the number is written
        ("Thief", "250.00", "INV-7", True),
        ("Steel Limited", "251.00", "INV-7", True),  # the name and the amount both differ a little
        ("Thief", "260.00", "INV-7", True),
        ("Bolt SA", "90.00", "INV-7", False),  # two suppliers may count their invoices in the same way
        ("Steel Ltd", "250.00", "INV-8", False),
    ],
)
def test_a_paid_invoice_is_held_when_it_comes_with_another_bank_account(service, people, name, amount, number, held):
    people.pay_file(pain([INV7]))
    file_id = service.files.upload("ana", "b.xml", pain([(OTHER, name, amount, number)], msg="M2"))
    people.enrol(OTHER)  # even when an approver let the new account in
    service.judging.check_lines(file_id)
    line = people.lines(file_id)[0]
    assert (line["state"], line["hold"]) == (("held", "doubt") if held else ("ready", None))
    if held:
        assert "at another bank account" in line["reason"] and "INV-7 was paid" in line["reason"]
        assert service.ledger.paid(bytes.fromhex(line["key"])).count == 0


def test_an_invoice_paid_in_euros_waits_in_the_account_in_dollars(service, people, tmp_path):
    people.pay_file(pain([INV7]))
    company = replace(service.company, id="dollars", currency="USD")
    ledger = PracticeLedger(tmp_path / "dollars-ledger", change_wait=1)
    dollars = Service(Store(tmp_path / "dollars"), ledger, company, wait_seconds=2)
    dollars.judging.beside = [service.store]
    there = People(dollars)
    dollars.people.open_account("ben")
    dollars.suppliers.of_account(STEEL, "Steel Ltd")
    there.enrol(STEEL)
    file_id = dollars.files.upload(
        "ana", "d.xml", pain([(*INV7, "USD"), (STEEL, "Steel Ltd", "9.00", "INV-8", "USD")], msg="D1")
    )
    assert there.states(file_id) == [("held", "doubt"), ("ready", None)]
    assert "INV-7 was paid" in there.lines(file_id)[0]["reason"]


SPELLINGS = [
    ("INV-2026/0417", "inv 2026/0417"),
    ("INV-2026/0417", "2026/0417"),
    ("2026/0417", "Rechnung Nr. 2026-0417"),
    ("INV-0779", "INV-779"),
    ("INV-7003", "INV-70O3"),
    ("L-11", "l-1I"),
]


@pytest.mark.parametrize("first, second", SPELLINGS)
def test_another_spelling_of_a_paid_number_is_the_same_invoice(service, people, first, second):
    people.pay_file(pain([(STEEL, "Steel", "70.00", first)]))
    file_id = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "70.50", second)], msg="M2"))
    assert people.states(file_id) == [("held", "repeat")]  # one code, so the contract asks for a second person


LOOKS_PAID = [("88", "BOLT/88")] + [
    ("INV-2026/0417", other)
    for other in (
        *("2026-417", "417", "INV-26/0417", "IN-2026/0417", "0417/2026", "SINV-2026/0417", "Facture n\u00b02026/0417"),
        *("RG-2026/417", "BILL-2026/417", "FV-2026/417", "RG-2026417", "Rechnung-417/2026"),
        *("INV-2026/0417-2", "INV-2026-0417-A", "1NV-2026/0417", "\u0406NV-2026/0417"),
    )
]


@pytest.mark.parametrize("first, second", LOOKS_PAID)
def test_a_number_that_only_looks_like_a_paid_one_needs_two_reasons(service, people, first, second):
    people.pay_file(pain([(STEEL, "Steel", "70.00", first)]))
    line = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "70.50", second)], msg="M2"))
    held = people.lines(line)[0]["id"]
    service.releasing.clear_doubt(people.user("ben"), held, "asked them")
    assert people.states(line) == [("held", "doubt")] and "A second approver" in people.lines(line)[0]["reason"]
    with pytest.raises(Problem):
        service.releasing.clear_doubt(people.user("ben"), held, "asked them again")
    service.releasing.clear_doubt(people.user("carla"), held, "saw both bills")
    assert people.states(line) == [("ready", None)]


def test_expected_equal_payments_such_as_rent_pass_for_that_supplier_and_amount(service, people):
    people.pay_file(pain([(STEEL, "Steel", "900.00", "RENT/11")]))
    second = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "900.00", "RENT/12")], msg="M2"))
    service.releasing.clear_doubt(people.user("ben"), people.lines(second)[0]["id"], "monthly rent", expected=True)
    batch = service.batches.make("ana", second)
    for name in ("ben", "carla"):  # 1800.00 on one day is above the limit for one person
        people.signs(name, "approve", batch)
    third = service.files.upload(
        "ana", "c.xml", pain([(STEEL, "Steel", "900.00", "RENT/1"), (STEEL, "Steel", "900.00", "RENT/12")], msg="M3")
    )
    assert people.states(third) == [
        ("ready", None),
        ("held", "repeat"),
    ]  # the same invoice still needs a second approval
    service.releasing.stop_expecting(people.user("ben"), STEEL, 90_000)
    service.judging.check_lines(third)
    assert people.states(third)[0] == ("held", "doubt")


def test_statements_follow_each_other_and_old_ones_never_change(service, people):
    people.pay_file(pain([INV7]))
    first = service.books.make_statement("ana")
    saved = service.store.one("SELECT xml FROM statements WHERE id=?", first)["xml"]
    people.pay_file(pain([B88], msg="M2"))
    second = service.books.make_statement("ana")
    (_, closing, one), (opening, _, two) = balanced(service, first), balanced(service, second)
    assert closing == opening and [e[2] for e in one] == ["M1-1"] and [e[2] for e in two] == ["M2-1"]
    assert service.store.one("SELECT xml FROM statements WHERE id=?", first)["xml"] == saved


# ---- crashes and lost networks ----


class Killed(BaseException):
    pass


@pytest.mark.parametrize("sent", [True, False])
def test_stop_around_the_send(service, people, monkeypatch, sent):
    """The process dies just before or just after the send. A new server pays once and records it."""
    real = service.ledger.send

    def dying(prepared):
        if "pay" in prepared.body:
            if sent:
                real(prepared)
            raise Killed
        real(prepared)

    monkeypatch.setattr(service.ledger, "send", dying)
    with pytest.raises(Killed):
        people.pay_file(pain([INV7, B88]))
    assert people.states(1) == [("sending", None)] * 2
    monkeypatch.setattr(service.ledger, "send", real)
    fresh = Service(service.store, service.ledger, COMPANY, wait_seconds=2)
    fresh.recover()
    fresh.recover()
    assert people.states(1) == [("paid", None)] * 2
    assert fresh.ledger.balance() == 1_000_000 - 98_050
    assert balanced(fresh, fresh.books.make_statement("ana"))[1] == 901_950


def test_network_lost_while_paying(service, people, monkeypatch):
    file_id = service.files.upload("ana", "a.xml", pain([INV7]))
    batch = service.batches.make("ana", file_id)
    with approval_alone(service):
        people.signs("ben", "approve", batch)

    def gone(_):
        raise LedgerDown("gone")

    monkeypatch.setattr(service.ledger, "send", gone)
    service.paying.pay(batch)
    assert people.states(file_id) == [("sending", None)]
    with pytest.raises((Problem, LedgerDown)):
        service.books.make_statement("ana")
    monkeypatch.undo()
    service.recover()
    assert people.states(file_id) == [("paid", None)]


def test_a_transaction_that_is_too_large_is_sent_again_in_smaller_parts(service, people, monkeypatch):
    send, sizes, dropped = service.ledger.send, [], set()

    def limited(prepared):
        body = json.loads(prepared.body)
        if "pay" in body or body["action"] == "pay":
            sizes.append(len((body.get("pay") or body["args"])["lines"]))
            if sizes[-1] > 8:
                return dropped.add(prepared.tx)
        send(prepared)

    outcome = service.ledger.outcome
    monkeypatch.setattr(service.ledger, "send", limited)
    monkeypatch.setattr(service.ledger, "outcome", lambda p: "failed" if p.tx in dropped else outcome(p))
    file_id = people.pay_file(pain([(STEEL, "Steel", f"{n}.00", f"A-{n}") for n in range(1, 21)]))
    assert set(people.states(file_id)) == {("paid", None)} and sizes == [
        20,
        12,
        6,
        6,
        6,
        2,
    ]  # the first with the approval


def test_lost_records_are_rebuilt_from_the_ledger(service, people, tmp_path):
    data = pain([INV7, B88])
    people.pay_file(data)
    fresh = Service(Store(tmp_path / "new.db"), service.ledger, COMPANY, wait_seconds=2)
    file_id = fresh.files.upload("ana", "a.xml", data)
    lines = fresh.store.all("SELECT * FROM lines WHERE file_id=?", file_id)
    assert [x["state"] for x in lines] == ["paid", "paid"] and lines[0]["tx"] == people.lines(1)[0]["tx"]
    assert balanced(fresh, fresh.books.make_statement("ana"))[:2] == (1_000_000, 901_950)


def test_statement_is_refused_when_records_and_ledger_differ(service, people, tmp_path):
    people.pay_file(pain([INV7]))
    people.pay_file(pain([B88], msg="M2"))
    fresh = Service(Store(tmp_path / "new.db"), service.ledger, COMPANY, wait_seconds=2)
    fresh.files.upload("ana", "a.xml", pain([INV7]))
    with pytest.raises(Problem, match="records and the ledger differ"):
        fresh.books.make_statement("ana")


def test_formula_of_the_batch_hash():
    from bankfile.ledger import merkle

    h = lambda b: hashlib.sha256(b).digest()  # noqa: E731
    leaves = [h(bytes([i])) for i in range(7)]
    for size in range(1, 8):
        root = merkle.root(leaves[:size])
        for i in range(size):
            node = leaves[i]
            for p in merkle.proof(leaves[:size], i):
                node = h(b"\1" + min(node, p) + max(node, p))
            assert node == root


def test_samples_run_through(service, people):
    file_id = service.files.upload(
        "ana", "d.xml", (Path(__file__).parent / "samples" / "own-number-and-supplier-number.xml").read_bytes()
    )
    assert people.states(file_id) == [("ready", None), ("held", "supplier"), ("ready", None)]
    assert (
        len(json.loads(people.lines(file_id)[0]["keys"])) == 2
    )  # some systems write their own number and the supplier's
    joined = service.files.upload(
        "ana", "o.xml", (Path(__file__).parent / "samples" / "joined-invoices.xml").read_bytes()
    )
    assert people.states(joined) == [("ready", None)]
    three = service.files.upload(
        "ana", "o2.xml", (Path(__file__).parent / "samples" / "three-suppliers.xml").read_bytes()
    )
    assert people.states(three) == [
        ("held", "doubt"),
        ("held", "unclear"),
        ("held", "supplier"),
    ]  # 1250.00 to Steel again
