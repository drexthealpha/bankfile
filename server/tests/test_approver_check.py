"""The approver's browser believes nothing the server says. Here the real check.js meets honest and dishonest servers."""

import base64
import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import BOLT, OTHER, STEEL, pain
from stellar_sdk import Keypair

from bankfile.ledger.practice import TOKEN

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
ROWS = [
    (STEEL, "Steel Ltd", "250.00", "INV-2026/0417"),
    (BOLT, "Bolt SA", "730.50", "SI-0002 - BOLT/88"),
    (STEEL, "Steel Ltd", "9.99", "INV-8"),
]


def browser(request, purpose, me, known=None, chain=None):
    done = subprocess.run(
        ["node", str(Path(__file__).with_name("check_runner.js"))],
        text=True,
        capture_output=True,
        timeout=60,
        input=json.dumps({"request": request, "purpose": purpose, "me": me, "known": known or {}, "chain": chain}),
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def office(service, people):
    """A batch that waits for approval, and what the contract would tell the approver's browser."""
    file_id = service.upload("ana", "run.xml", pain(ROWS))
    batch_id = service.make_batch("ana", file_id)
    suppliers = service.store.all("SELECT * FROM suppliers")
    chain = {
        "approvers": [a["address"] for a in service.approvers()],
        "token": TOKEN,
        "payees": {s["payee_hash"]: service.ledger.payee(bytes.fromhex(s["payee_hash"])) for s in suppliers},
    }
    return people, batch_id, chain, people.keys["ben"].public_key


def asked(people, purpose="approve", subject=""):
    return people.service.begin(people.user("ben"), purpose, str(subject))


def test_an_honest_list_is_accepted(office):
    people, batch, chain, me = office
    answer = browser(asked(people, subject=batch), "approve", me, chain=chain)["ok"]
    assert [(line["name"], line["account"], line["invoices"], line["cents"]) for line in answer["lines"]] == [
        ("Steel Ltd", STEEL, ["INV-2026/0417"], 25_000),
        ("Bolt SA", BOLT, ["SI-0002", "BOLT/88"], 73_050),
        ("Steel Ltd", STEEL, ["INV-8"], 999),
    ]
    assert ["Total", "990.49"] in answer["facts"] and answer["onNetwork"]
    assert people.service.company.salt.hex() not in json.dumps(answer)  # the browser keeps only a hash of the secret
    assert (
        browser(asked(people, subject=batch), "approve", me)["ok"]["onNetwork"] is False
    )  # practice: no contract to ask
    assert "ok" in browser(
        asked(people, subject=batch), "approve", me, answer["known"], chain
    )  # and knows the company again


def show(field, value, line=0):
    return lambda check: check["lines"][line].update({field: value})


@pytest.mark.parametrize(
    "lie, words",
    [
        (show("cents", 25_001), "not the list you would sign"),
        (show("invoices", ["INV-2026/0418"]), "not the list you would sign"),
        (show("invoices", ["SI-0002"], 1), "not the list you would sign"),
        (show("account", OTHER), "not the list you would sign"),
        (show("address", Keypair.random().public_key), "not the list you would sign"),
        (show("seq", 2), "not the list you would sign"),
        (show("name", "Steel Ltd\u202e"), "hidden characters"),
        (show("invoices", []), "cannot be paid"),
        (lambda check: check["lines"].pop(), "not the list you would sign"),
        (lambda check: check["lines"].reverse(), "not the list you would sign"),
        (lambda check: check["lines"].clear(), "not the list you would sign"),
        (lambda check: check["company"].update(salt="00" * 32), "not the list you would sign"),
    ],
)
def test_a_server_that_shows_another_list_gets_no_signature(office, lie, words):
    people, batch, chain, me = office
    request = asked(people, subject=batch)
    lie(request["check"])
    assert words in browser(request, "approve", me, chain=chain)["refused"]


def test_a_server_that_asks_to_sign_another_list_gets_no_signature(office):
    """The list on the screen is the true one, the request belongs to a batch with a larger payment."""
    people, batch, chain, me = office
    service, honest = people.service, asked(people, subject=batch)
    other = service.make_batch(
        "ana", service.upload("ana", "x.xml", pain([(BOLT, "Bolt SA", "9000.00", "B-9")], msg="M2"))
    )
    swapped = honest | {"payload": asked(people, subject=other)["payload"]}
    assert "not the list you would sign" in browser(swapped, "approve", me, chain=chain)["refused"]


def test_an_address_the_contract_does_not_know_is_refused(office):
    """List and code agree with each other, but the money would go to an address the contract does not hold."""
    people, batch, chain, me = office
    service, thief = people.service, Keypair.random().public_key
    frozen = service.store.one("SELECT frozen FROM batch_lines WHERE batch_id=? AND position=0", batch)["frozen"]
    service.store.run(
        "UPDATE batch_lines SET frozen=? WHERE batch_id=? AND position=0",
        json.dumps(json.loads(frozen)[:4] + [thief]),
        batch,
    )
    service.store.run(
        "UPDATE batches SET root=? WHERE id=?",
        service.ledger.batch_root(list(service._batch_lines(batch).values())).hex(),
        batch,
    )
    refused = browser(asked(people, subject=batch), "approve", me, chain=chain)["refused"]
    assert "The contract pays Steel Ltd at" in refused and thief in refused
    chain["payees"] = {}
    assert "no address" in browser(asked(people, subject=batch), "approve", me, chain=chain)["refused"]


def test_a_total_that_does_not_fit_the_list_is_refused(office):
    people, batch, chain, me = office
    request = asked(people, subject=batch)
    body = json.loads(base64.b64decode(request["payload"]))
    body["args"]["total"] += 1
    request["payload"] = base64.b64encode(json.dumps(body).encode()).decode()
    assert "adds up to 990.49 in 3 lines" in browser(request, "approve", me, chain=chain)["refused"]


def test_other_ways_to_mislead_an_approver(office):
    people, batch, chain, me = office
    request = asked(people, subject=batch)
    known = browser(request, "approve", me, chain=chain)["ok"]["known"]
    assert "called Steel Ltd" in browser(renamed(request), "approve", me, known, chain)["refused"]
    assert "not the company account" in browser(request, "approve", me, known | {"secret": "0" * 64}, chain)["refused"]
    assert (
        "not what it says" in browser(request, "cancel", me, chain=chain)["refused"]
    )  # pressed one button, got another request
    assert "not an approver" in browser(request, "approve", me, chain=chain | {"approvers": []})["refused"]
    assert "not what it says" in browser(request, "approve", people.keys["carla"].public_key, chain=chain)["refused"]


def renamed(request):
    request = copy.deepcopy(request)
    request["check"]["lines"][0]["name"] = "Bolt SA"
    return request


def test_repeats_and_supplier_links_are_checked_too(office):
    people, _, chain, me = office
    service = people.service
    people.pay_file(pain([(BOLT, "Bolt SA", "20.00", "B-1")], msg="M3"))
    again = service.upload("ana", "r.xml", pain([(BOLT, "Bolt SA", "20.00", "B 1/")], msg="M4"))
    line = people.lines(again)[0]["id"]
    if people.states(again) != [("held", "repeat")]:  # "B 1/" is not clean: the clerk types the number
        service.set_references("ana", line, [("B-1", "")])
    request = asked(people, "repeat", line)
    answer = browser(request, "repeat", me, chain=chain)["ok"]
    assert answer["lines"][0]["seq"] == 2 and ["Total", "20.00"] not in answer["facts"]
    for field, value in (("cents", 1_999), ("invoices", ["B-2"]), ("account", STEEL), ("seq", 3)):
        lied = copy.deepcopy(request)
        lied["check"]["lines"][0][field] = value
        assert "not the one you would allow" in browser(lied, "repeat", me, chain=chain)["refused"]

    service._supplier_of(OTHER, "New BV")
    people.enrol(OTHER, "ben", confirm=False)
    request = asked(people, "link", OTHER)
    facts = dict(browser(request, "link", me, chain=chain)["ok"]["facts"])
    assert facts["Bank account"] == OTHER and facts["Will be paid at"] == service._supplier(OTHER)["address"]
    request["check"]["supplier"] |= {"account": STEEL, "name": "Steel Ltd"}  # the thief's wallet, shown as Steel's
    assert "not the one in the request" in browser(request, "link", me, chain=chain)["refused"]
    assert "ok" in browser(asked(people, "pause"), "pause", me, chain=chain)


def test_a_change_of_approvers_shows_both_addresses(office):
    people, _, chain, me = office
    carla, dora = people.keys["carla"].public_key, people.add("dora")
    request = asked(people, "approver_request", f"{carla}>{dora}")
    facts = dict(browser(request, "approver_request", me, chain=chain)["ok"]["facts"])
    assert facts["Leaves"].startswith(carla) and facts["Joins"].startswith(dora)
    assert (
        dict(
            browser(asked(people, "approver_request", f">{dora}"), "approver_request", me, chain=chain)["ok"]["facts"]
        )["Leaves"]
        == "nobody"
    )


def test_the_company_secret_goes_only_to_approvers(service, people):
    service._supplier_of(OTHER, "New BV")
    token = service.invite(people.user("ben"), OTHER)
    asked_supplier = service.supplier_next(token, Keypair.random().public_key)
    assert "check" not in asked_supplier and service.company.salt.hex() not in json.dumps(asked_supplier)
    with pytest.raises(ValueError, match="Only an approver"):
        service.begin(people.user("ana"), "pause")
