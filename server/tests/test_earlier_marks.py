"""The 32 checks of an earlier test round, carried over to this server. The names keep their old numbers.

They were written for a server without approvals, so the steps differ: here two people act and suppliers sign themselves.
Five checks expect something else today, because a later rule replaced the old one. Those say "changed" in their name.
The checks on the public ledger (accounts, a real kill, 1,000 lines) run in test_server.py and test_testnet.py."""

import json

import pytest
from conftest import COMPANY
from helpers import BOLT, OTHER, STEEL, pain
from test_payments import Killed, balanced

from bankfile.service import Problem, Service
from bankfiles import xmlsafe

FIRST = (STEEL, "Steel Ltd", "250.00", "RE-2026-0417")
UNKNOWN = [(OTHER, "Unknown BV", "99.00", "UNK-3"), (OTHER, "Unknown BV", "77.00", "UNK-4")]


def report(service, file_id):
    root = xmlsafe.read(service.books.status_report(file_id))
    assert xmlsafe.schema_errors(root, "pain.002.001.03") == []
    return root.findtext(".//{*}GrpSts"), [s.text for s in root.iterfind(".//{*}TxSts")]


def spent(service):
    return 1_000_000 - service.ledger.balance()


@pytest.fixture
def ordinary(service, people):
    """One known supplier paid, two lines of an unknown one held."""
    return people.pay_file(pain([FIRST, *UNKNOWN]))


def test_0_known_paid_unknown_held(service, people, ordinary):
    assert (
        people.states(ordinary) == [("paid", None), ("held", "supplier"), ("held", "supplier")]
        and spent(service) == 25_000
    )


def test_1a_1b_statement_and_status_fit_the_schema(service, people, ordinary):
    balanced(service, service.books.make_statement("ana"))
    assert report(service, ordinary) == ("PART", ["ACSC", "PDNG", "PDNG"])


def test_1c_a_file_that_breaks_the_format_is_refused(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([FIRST]).replace(b"<PmtMtd>TRF</PmtMtd>", b""))
    assert people.lines(file_id) == [] and report(service, file_id) == ("RJCT", [])


def test_1d_the_same_file_again_is_refused_and_still_reported_paid(service, people, ordinary):
    with pytest.raises(Problem, match="already uploaded"):
        service.files.upload("ana", "again.xml", pain([FIRST, *UNKNOWN]))
    assert report(service, ordinary)[1][0] == "ACSC" and spent(service) == 25_000


def test_8a_to_8d_release_and_reject(service, people, ordinary):
    _, three, four = people.lines(ordinary)
    with pytest.raises(Problem):  # 8a: no address, so nothing to approve
        service.batches.make("ana", ordinary)
    service.releasing.reject("ana", four["id"])
    people.enrol(OTHER)
    assert people.states(ordinary)[1:] == [("ready", None), ("refused", None)]  # 8b: rejected stays rejected
    people.signs("ben", "approve", service.batches.make("ana", ordinary))
    assert spent(service) == 25_000 + 9_900
    with pytest.raises(Problem):  # 8c: once only
        service.batches.make("ana", ordinary)
    with pytest.raises(Problem):
        service.releasing.reject("ana", three["id"])
    assert report(service, ordinary)[1] == ["ACSC", "ACSC", "RJCT"]  # 8d


def test_2a_changed_no_reference_is_held_until_typed(service, people):
    file_id = service.files.upload("ana", "a.xml", pain([(STEEL, "Steel", "41.00", "")]))
    assert people.states(file_id) == [("held", "reference")]


def test_2b_the_same_again_without_reference_is_not_paid(service, people):
    first = service.files.upload("ana", "a.xml", pain([(STEEL, "Steel", "41.00", "")]))
    service.releasing.set_references("ana", people.lines(first)[0]["id"], [("R-1", "")])
    people.signs("ben", "approve", service.batches.make("ana", first))
    second = service.files.upload("ana", "b.xml", pain([(STEEL, "Steel", "41.00", "")], msg="M2"))
    assert people.states(second) == [("held", "reference")]
    service.releasing.set_references("ana", people.lines(second)[0]["id"], [("R-2", "")])
    assert people.states(second) == [("held", "doubt")] and spent(service) == 4_100


def test_3a_3b_new_numbers_or_other_spelling_do_not_pay_again(service, people, ordinary):
    for n, text in enumerate(("RE-2026-0417", "re/2026/0417")):
        file_id = service.files.upload("ana", "b.xml", pain([(*FIRST[:3], text)], msg=f"N{n}"))
        assert people.states(file_id) == [("held", "repeat")]
    spaced = service.files.upload("ana", "c.xml", pain([(*FIRST[:3], "re 2026 / 0417")], msg="N9"))
    assert people.states(spaced) == [("held", "many")] and spent(service) == 25_000


def test_3c_changed_another_invoice_of_the_same_amount_waits_for_an_approver(service, people, ordinary):
    file_id = service.files.upload("ana", "b.xml", pain([(*FIRST[:3], "RE-2026-0418")], msg="N"))
    assert people.states(file_id) == [("held", "doubt")]
    service.releasing.clear_doubt(people.user("ben"), people.lines(file_id)[0]["id"], "another delivery")
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    assert spent(service) == 50_000


def test_3d_a_repeat_is_paid_only_when_confirmed(service, people, ordinary):
    file_id = service.files.upload("ana", "b.xml", pain([(*FIRST[:3], "re/2026/0417")], msg="N"))
    with pytest.raises(Problem):
        service.batches.make("ana", file_id)
    people.signs("ben", "repeat", people.lines(file_id)[0]["id"])
    batch = service.batches.make("ana", file_id)
    people.signs("carla", "approve", batch)
    people.signs("ben", "approve", batch)  # carla linked this supplier, so she is not enough
    assert spent(service) == 50_000


def test_3e_an_earlier_held_copy_is_not_paid_after_the_later_one(service, people):
    row = (OTHER, "New BV", "6.00", "Z-1")
    first = service.files.upload("ana", "a.xml", pain([row]))
    second = service.files.upload("ana", "b.xml", pain([(*row[:3], "Z/1")], msg="N"))
    people.enrol(OTHER)
    assert (people.states(first), people.states(second)) == ([("ready", None)], [("held", "busy")])
    service.releasing.reject("ana", people.lines(first)[0]["id"])
    people.signs("ben", "approve", service.batches.make("ana", second))
    third = service.files.upload("ana", "c.xml", pain([row], msg="N3"))
    assert people.states(third) == [("held", "repeat")] and spent(service) == 600


def test_4a_changed_one_account_pays_one_currency(service, people):
    """One contract holds one token. Lines in another currency are refused; the others are still paid."""
    rows = [(BOLT, "Bolt", "11.10", "E-1"), (BOLT, "Bolt", "5.00", "G-1", "GBP"), (BOLT, "Bolt", "22.20", "U-1", "USD")]
    file_id = people.pay_file(pain(rows))
    assert people.states(file_id) == [("paid", None), ("refused", None), ("refused", None)]
    balanced(service, service.books.make_statement("ana"))  # 4b, changed: one statement, in the account's currency


@pytest.mark.parametrize("change", ["group count", "group sum", "batch count", "batch sum"])
def test_6_wrong_totals_are_refused_with_a_valid_message(service, people, change):
    data = pain([FIRST, (BOLT, "Bolt", "4.00", "W-1")])
    block = b"<PmtMtd>TRF</PmtMtd>"
    data = {
        "group count": pain([FIRST], count=5),
        "group sum": pain([FIRST], total="8.00"),
        "batch count": data.replace(block, block + b"<NbOfTxs>3</NbOfTxs>"),
        "batch sum": data.replace(block, block + b"<CtrlSum>6.00</CtrlSum>"),
    }[change]
    assert report(service, service.files.upload("ana", "a.xml", data)) == ("RJCT", []) and spent(service) == 0


def test_6_changed_three_decimals_refuse_the_line(service, people):
    assert people.states(service.files.upload("ana", "a.xml", pain([(STEEL, "Steel", "1.005", "W-9")]))) == [
        ("refused", None)
    ]


def test_6_no_sum_given_is_allowed(service, people):
    data = pain([FIRST]).replace(b"<CtrlSum>250.00</CtrlSum>", b"")
    assert b"CtrlSum" not in data and people.states(people.pay_file(data)) == [("paid", None)]


def test_9a_9b_9c_a_wallet_that_cannot_receive(service, people):
    file_id = service.files.upload(
        "ana", "a.xml", pain([(STEEL, "Steel", "3.00", "N-2"), (BOLT, "Bolt", "4.00", "N-3")])
    )
    batch = service.batches.make("ana", file_id)
    address = service.suppliers.get(BOLT)["address"]
    service.ledger.db.execute("DELETE FROM setting WHERE name=?", ("token:" + address,))
    people.signs("ben", "approve", batch)
    assert people.states(file_id) == [("paid", None), ("held", "ledger")] and spent(service) == 300
    service.ledger._do_accept_token({}, "", address)
    service.releasing.try_again("ana", people.lines(file_id)[1]["id"])
    people.signs("ben", "approve", service.batches.make("ana", file_id))
    assert spent(service) == 700


@pytest.mark.parametrize("when, at", [("before", 1), ("after", 1), ("after", 2), ("expired", 1)])
def test_7a_to_7d_a_crash_pays_every_line_once(service, people, monkeypatch, when, at):
    rows = [((STEEL, BOLT)[n % 2], "X", f"{n + 1}.00", f"C-{n}") for n in range(70)]
    monkeypatch.setattr("bankfile.paying.LINES_PER_PAYMENT", 30)
    real, seen = service.ledger.send, []

    def dying(prepared):
        if json.loads(prepared.body)["action"] == "pay":
            seen.append(prepared)
            if len(seen) == at and when != "after":
                raise Killed
        real(prepared)
        if len(seen) == at and when == "after":
            raise Killed

    file_id = service.files.upload("ana", "a.xml", pain(rows))
    batch = service.batches.make("ana", file_id)
    people.signs("ben", "approve", batch) if service.batches.get(batch)["approvals_needed"] == 2 else None
    monkeypatch.setattr(service.ledger, "send", dying)
    with pytest.raises(Killed):
        people.signs("carla", "approve", batch)
    monkeypatch.setattr(service.ledger, "send", real)
    if when == "expired":
        service.store.run("UPDATE sends SET valid_until=1")
    fresh = Service(service.store, service.ledger, COMPANY, wait_seconds=2)
    fresh.recover()
    assert set(people.states(file_id)) == {("paid", None)} and spent(service) == sum(range(1, 71)) * 100
    assert len(balanced(fresh, fresh.books.make_statement("ana"))[2]) == 70
