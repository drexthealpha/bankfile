"""The approver's browser believes nothing the server says. Here the real check.js meets honest and dishonest servers."""

import base64
import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import BOLT, OTHER, STEEL, coded, pain
from stellar_sdk import Keypair

from bankfile import rules
from bankfile.ledger.practice import TOKEN

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
ROWS = [
    (STEEL, "Steel Ltd", "250.00", "INV-2026/0417"),
    (BOLT, "Bolt SA", "730.50", "SI-0002 - BOLT/88"),
    (STEEL, "Steel Ltd", "9.99", "INV-8"),
]


PAGES = {}  # {address: page key}, as each person's browser knows its own


def browser(request, purpose, me, known=None, chain=None, **more):
    page = PAGES.get(me, me)
    given = {"request": request, "purpose": purpose, "me": me, "page": page, "known": known or {}, "chain": chain}
    done = subprocess.run(
        ["node", str(Path(__file__).with_name("check_runner.js"))],
        text=True,
        capture_output=True,
        timeout=60,
        input=json.dumps(given | more),
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def office(service, people):
    """A batch that waits for approval, and what the contract would tell the approver's browser."""
    file_id = service.files.upload("ana", "run.xml", pain(ROWS))
    batch_id = service.batches.make("ana", file_id)
    suppliers = service.store.all("SELECT * FROM suppliers")
    PAGES.update(service.ledger.people())
    chain = {
        "people": [{"address": address, "page": page} for address, page in service.ledger.people().items()],
        "token": TOKEN,
        "payees": {s["payee_hash"]: service.ledger.payee(bytes.fromhex(s["payee_hash"])) for s in suppliers},
    }
    return people, batch_id, chain, people.keys["ben"].public_key


def asked(people, purpose="approve", subject=""):
    return people.service.signing.begin(people.user("ben"), purpose, str(subject))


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


@pytest.mark.parametrize(
    "paid",
    ["RG-2026/417", "417", "26-0417", "0417/2026", "SINV-2026/00417", "bill 2026417"]
    + ["FV-2026/417", "SI-2026/417", "PINV-2026/417", "INV-2026/0417-A", "RE 417"],
)
def test_a_new_browser_finds_the_paid_spelling_on_the_ledger_when_the_server_keeps_silent(office, paid):
    people, batch, chain, me = office
    company = people.service.company
    chain |= {"paid": [rules.payment_key(company.salt, company.id, STEEL, paid).hex()]}
    lines = browser(asked(people, subject=batch), "approve", me, chain=chain)["ok"]["lines"]
    assert [bool(line.get("looks")) for line in lines] == [True, False, False]


@pytest.mark.parametrize("bill", ["INV-2026-0417-2", "INV 417/2"])
def test_a_bill_sent_again_with_a_number_behind_is_found_too(service, people, bill):
    batch = service.batches.make(
        "ana", service.files.upload("ana", "run.xml", pain([(STEEL, "Steel", "250.00", bill)]))
    )
    PAGES.update(service.ledger.people())
    payees = {
        s["payee_hash"]: service.ledger.payee(bytes.fromhex(s["payee_hash"]))
        for s in service.store.all("SELECT * FROM suppliers")
    }
    known = [{"address": address, "page": page} for address, page in service.ledger.people().items()]
    for paid, warned in (("INV-2026-0417", True), ("INV-2026-0416", False)):
        key = rules.payment_key(service.company.salt, service.company.id, STEEL, paid).hex()
        chain = {"people": known, "token": TOKEN, "payees": payees, "paid": [key]}
        answer = browser(asked(people, subject=batch), "approve", people.keys["ben"].public_key, chain=chain)["ok"]
        assert bool(answer["lines"][0].get("looks")) is warned


def test_a_server_that_asks_to_sign_another_list_gets_no_signature(office):
    """The list on the screen is the true one, the request belongs to a batch with a larger payment."""
    people, batch, chain, me = office
    service, honest = people.service, asked(people, subject=batch)
    other = service.batches.make(
        "ana", service.files.upload("ana", "x.xml", pain([(BOLT, "Bolt SA", "9000.00", "B-9")], msg="M2"))
    )
    bad = asked(people, subject=other)
    assert "not the same" in browser(honest | {"payload": bad["payload"]}, "approve", me, chain=chain)["refused"]
    swapped = honest | {part: bad[part] for part in ("payload", "page_payload")}
    assert "not the list you would sign" in browser(swapped, "approve", me, chain=chain)["refused"]


def test_an_address_the_contract_does_not_know_is_refused(office):
    """List and code agree with each other, but the money would go to an address the contract does not hold."""
    people, batch, chain, me = office
    service, thief = people.service, Keypair.random().public_key
    frozen = service.store.one("SELECT frozen FROM batch_lines WHERE batch_id=? AND position=0", batch)["frozen"]
    service.store.run(
        "UPDATE batch_lines SET frozen=? WHERE batch_id=? AND position=0",
        json.dumps(json.loads(frozen)[:4] + [thief, 0]),
        batch,
    )
    service.store.run(
        "UPDATE batches SET root=? WHERE id=?",
        service.ledger.batch_root(list(service.batches.lines(batch).values())).hex(),
        batch,
    )
    refused = browser(asked(people, subject=batch), "approve", me, chain=chain)["refused"]
    assert "The contract pays Steel Ltd at" in refused and thief in refused
    chain["payees"] = {}
    assert "no address" in browser(asked(people, subject=batch), "approve", me, chain=chain)["refused"]


def test_a_total_that_does_not_fit_the_list_is_refused(office):
    people, batch, chain, me = office
    request = asked(people, subject=batch)
    for part in ("payload", "page_payload"):
        body = json.loads(base64.b64decode(request[part]))
        body["args"]["total"] += 1
        request[part] = base64.b64encode(json.dumps(body).encode()).decode()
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
    unknown = browser(request, "approve", me, chain=chain | {"people": []})
    assert "does not know you in this browser" in unknown["refused"]
    assert "not what it says" in browser(request, "approve", people.keys["carla"].public_key, chain=chain)["refused"]


def renamed(request):
    request = copy.deepcopy(request)
    request["check"]["lines"][0]["name"] = "Bolt SA"
    return request


def test_repeats_and_supplier_links_are_checked_too(office):
    people, _, chain, me = office
    service = people.service
    people.pay_file(pain([(BOLT, "Bolt SA", "20.00", "B-1")], msg="M3"))
    again = service.files.upload("ana", "r.xml", pain([(BOLT, "Bolt SA", "20.00", "B 1/")], msg="M4"))
    line = people.lines(again)[0]["id"]
    if people.states(again) != [("held", "repeat")]:  # "B 1/" is not clean: the clerk types the number
        service.releasing.set_references("ana", line, [("B-1", "")])
    request = asked(people, "repeat", line)
    answer = browser(request, "repeat", me, chain=chain)["ok"]
    assert answer["lines"][0]["seq"] == 2 and ["Total", "20.00"] not in answer["facts"]
    for field, value in (("cents", 1_999), ("invoices", ["B-2"]), ("account", STEEL), ("seq", 3)):
        lied = copy.deepcopy(request)
        lied["check"]["lines"][0][field] = value
        assert "not the one you would allow" in browser(lied, "repeat", me, chain=chain)["refused"]

    service.suppliers.of_account(OTHER, "New BV")
    code, order = "ab" * 32, people.order("ben", "New BV")
    request = asked(people, "vouch", f"{order}|{OTHER}|{code}")
    facts = dict(browser(request, "vouch", me, chain=chain, code=code)["ok"]["facts"])
    assert (facts["Supplier"], facts["Bank account"]) == ("New BV", OTHER)
    # The server puts a code of its own, or another supplier, in the place of what the page made and shows.
    assert "not the code" in browser(request, "vouch", me, chain=chain, code="cd" * 32)["refused"]
    request["check"]["supplier"] |= {"account": STEEL, "name": "Steel Ltd"}
    assert "not the one in the request" in browser(request, "vouch", me, chain=chain, code=code)["refused"]
    assert "ok" in browser(asked(people, "pause"), "pause", me, chain=chain)


def test_a_change_of_approvers_shows_both_addresses(office):
    people, _, chain, me = office
    carla, erin = people.keys["carla"].public_key, people.add("erin")
    page = people.pages["erin"].public_key

    def facts(subject):
        return dict(
            browser(asked(people, "approver_request", subject), "approver_request", me, chain=chain)["ok"]["facts"]
        )

    shown = facts(f"{carla}>{erin}>{page}")
    assert shown["Leaves"].startswith(carla) and shown["Joins"].startswith(erin) and shown["Key of the page"] == page
    assert facts(f">{erin}>{page}")["Leaves"] == "nobody"


def test_the_company_secret_never_goes_to_suppliers(service, people):
    service.suppliers.of_account(OTHER, "New BV")
    token = people.sends_link(OTHER)
    key = Keypair.random()
    said = service.supplier_page.next(token, key.public_key, coded(service, people.codes[token], OTHER, key.public_key))
    assert "check" not in said and service.company.salt.hex() not in json.dumps(said)
    with pytest.raises(ValueError, match="Only an approver"):
        service.signing.begin(people.user("ana"), "pause")
