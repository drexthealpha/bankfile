"""End to end over HTTP against the real server process, including kill -9 between sending and recording.

Runs on the practice ledger. With BANKFILE_TESTNET=1 the same test also runs on Stellar testnet (some minutes)."""

import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests
from helpers import BOLT, STEEL, pain
from over_http import Browser, Server, enrol
from stellar_sdk import Keypair

from bankfile.__main__ import check_pages
from bankfiles import xmlsafe

LEDGERS = ["practice"] + (["testnet"] if os.environ.get("BANKFILE_TESTNET") else [])


@pytest.fixture
def server_for(tmp_path):
    """Makes servers and stops them at the end, also when a test fails."""
    made = []
    yield lambda ledger: made.append(Server(tmp_path, ledger)) or made[-1]
    for server in made:
        server.kill()


@pytest.mark.parametrize("ledger", LEDGERS)
def test_whole_loop_with_kill_between_send_and_record(tmp_path, server_for, ledger):
    server = server_for(ledger)
    server.start(BANKFILE_TEST_PAUSE_AFTER_SEND="600")
    passwords = server.passwords()
    ana, ben, carla, dora = (Browser(server, name, passwords[name]) for name in ("ana", "ben", "carla", "dora"))
    for person in (ana, ben, carla, dora):
        person.make_key()
    ben.post("open")
    assert ana.get("home")["balance"] == 1_000_000

    def states(file_id):
        return [line["state"] for line in ana.get(f"files/{file_id}")["lines"]]

    # Upload: one line is ready after its supplier signs, one has no reference, one names an unknown supplier.
    rows = [
        (STEEL, "Steel Ltd", "1250.00", "INV-7"),
        (STEEL, "Steel Ltd", "20.00", ""),
        (BOLT, "Bolt SA", "730.50", "B88"),
    ]
    order = dora.orders()
    first = ana.upload(pain(rows))
    assert states(first) == ["held"] * 3
    enrol(server, *dora.sends_link(STEEL, order=order), Keypair.random())
    assert states(first) == ["ready", "held", "held"]  # the clerk still has something to do in this file
    batch = ana.post(f"files/{first}/batch")["batch"]

    # Above the limit: two approvals. The second one pays, and the server is killed after sending and before recording.
    ben.sign("approve", batch)
    with pytest.raises(requests.RequestException), ThreadPoolExecutor(1) as pool:
        second = pool.submit(carla.sign, "approve", batch)
        server.wait_for(lambda: "TEST: sent, not yet recorded" in server.output.read_text(), 120)
        assert states(first)[0] == "sending"
        server.kill()
        second.result()
    if ledger == "testnet":
        time.sleep(8)  # the ledger closes while the server is dead
    server.start()
    server.wait_for(lambda: states(first)[0] == "paid", 180)
    assert ana.get("home")["balance"] == 875_000  # paid once

    # The remade file with a new number pays nothing again; another restart changes nothing.
    again = ana.upload(pain(rows[:1], msg="M2"))
    assert "already paid once" in ana.get(f"files/{again}")["lines"][0]["reason"]
    server.kill()
    server.start()
    assert ana.get("home")["balance"] == 875_000

    # The statement balances and fits the official schema; so does the status report.
    ana.post("statements")
    statement = xmlsafe.read(ana.get("statements/1.xml"))
    assert xmlsafe.schema_errors(statement, "camt.053.001.02") == []
    assert [a.text for a in statement.iterfind(".//{*}Bal/{*}Amt")] == ["10000.00", "8750.00"]
    assert [e.findtext("{*}Amt") for e in statement.iterfind(".//{*}Ntry")] == ["1250.00"]
    status = xmlsafe.read(ana.get(f"files/{first}/status.xml"))
    assert xmlsafe.schema_errors(status, "pain.002.001.03") == []
    assert [s.text for s in status.iterfind(".//{*}TxSts")] == ["ACSC", "PDNG", "PDNG"]
    if ledger == "testnet":  # shown with pytest -s
        print(
            (tmp_path / "data" / "stellar.json").read_text(), [e.text for e in statement.iterfind(".//{*}AddtlNtryInf")]
        )


def test_doors_are_closed(tmp_path, server_for):
    server = server_for("practice")
    server.start()
    passwords = server.passwords()
    ana, ben = (Browser(server, name, passwords[name]) for name in ("ana", "ben"))
    for path in ("home", "files/1", "people", "orders", "suppliers", "statements", "log", "statements/1.xml"):
        assert requests.get(f"{server.url}/api/{path}", timeout=9).status_code == 401
    assert ana.ask("POST", "open").status_code == 403  # a preparer may not
    assert ben.ask("POST", "files").status_code == 403
    assert requests.get(server.url + "/api/supplier/wrong", timeout=9).status_code == 400
    dora = Browser(server, "dora", passwords["dora"])
    dora.make_key(), ana.make_key(), ben.make_key()
    carla = Browser(server, "carla", passwords["carla"])
    carla.make_key(), ben.post("open")
    ana.upload(pain([(STEEL, "Steel Ltd", "20.00", "")]))
    for action, wrong in {
        "reference": (ben, dora),
        "reject": (ben, dora),
        "again": (dora,),
        "clear": (ana, dora),
    }.items():
        assert {person.ask("POST", f"lines/1/{action}", json={"parts": []}).status_code for person in wrong} == {403}
    headers = ana.ask("GET", "home").headers
    assert headers["Access-Control-Allow-Origin"] == f"http://localhost:{server.port}"  # the pages, and nobody else
    assert "Set-Cookie" not in headers and headers["Content-Security-Policy"].startswith("default-src 'none'")
    wrong = {"name": "ben", "password": "x"}
    tries = [requests.post(server.url + "/api/login", json=wrong, timeout=9).status_code for _ in range(6)]
    assert tries == [400] * 5 + [429]
    database = (tmp_path / "data" / "bankfile.db").read_bytes()
    assert not any(p.encode() in database for p in passwords.values())
    assert (tmp_path / "data" / "company.json").stat().st_mode & 0o077 == 0


def test_an_approver_adds_a_person_and_gives_a_new_password(server_for):
    server = server_for("practice")
    server.start()
    passwords = server.passwords()
    ana, ben, dora = (Browser(server, name, passwords[name]) for name in ("ana", "ben", "dora"))
    for person in (ana, dora):
        assert person.ask("POST", "people", json={"name": "ana"}).status_code == 403
    erin = Browser(server, "erin", ben.post("people", name=" Erin ", role="colleague")["password"])
    assert erin.get("home")["me"]["role"] == "colleague"
    assert ben.ask("POST", "people", json={"name": "finn"}).status_code == 400  # a new person needs a work
    assert ben.ask("POST", "people", json={"name": "a b", "role": "approver"}).status_code == 400
    word = ben.post("people", name="dora", role="approver")["password"]
    assert dora.ask("GET", "home").status_code == 401  # whoever was signed in with the old one is out
    assert Browser(server, "dora", word).get("home")["me"]["role"] == "colleague"  # the work stays
    said = [row["what"] for row in ben.get("log")["rows"]]
    assert "gave dora a new password" in said and word not in str(said)


def test_a_company_s_pages_cannot_come_from_its_server():
    check_pages("https://pay.example.com", "https://pages.example.org/bankfile")
    for pages in ("", "https://pay.example.com", "https://pay.example.com:444/pages", "http://pages.example.org"):
        with pytest.raises(SystemExit, match="at another host"):
            check_pages("https://pay.example.com", pages)
