"""A company further down the chain has no wallet. Who pays it sends it a link, and its new address comes back by itself."""

import base64
import time

import pytest
from helpers import STEEL, pain, sign
from stellar_sdk import Keypair
from test_early import bill, hand_on, pass_on

from bankfile.core import DAY, Problem
from bankfile.ledger.merkle import code_message
from bankfile.web import create_app


def ask(service, path, **said):
    answer = create_app(service).test_client().post(f"/api/{path}/wallet", json=said)
    return answer.json["token"] if answer.status_code == 200 else answer.json["problem"]


def make(service, token, code, key=None, signs=None):
    """What the page behind the link does. Returns the answer to the last thing it asked."""
    key, client = key or Keypair.random(), create_app(service).test_client()
    address = key.public_key
    said = code.sign(code_message(service.ledger.address, b"", address))
    asked = client.post(
        f"/api/wallet/{token}/next", json={"address": address, "said": base64.b64encode(said).decode()}
    ).json
    if "payload" not in asked:
        return asked
    signature = base64.b64encode(sign(signs or key, asked)).decode()
    return client.post(
        f"/api/wallet/{token}/signed", json={"id": asked["id"], "address": address, "signature": signature}
    ).json


def test_each_company_in_the_chain_makes_its_wallet_behind_a_link_and_is_paid(service, people, monkeypatch):
    file_id, token, key = bill(service, people)
    line = people.lines(file_id)[0]
    ore, mine, code, other = (Keypair.random() for _ in range(4))
    first = ask(service, f"supplier/{token}", line=line["id"], code=code.raw_public_key().hex())
    assert make(service, first, code, ore) == {"tx": ""}
    seen = create_app(service).test_client().get(f"/api/wallet/{first}").json
    assert seen["address"] == ore.public_key and seen["company"] == "Us"
    assert seen["key"] == ""  # nothing of the bill is for anybody yet, so there is no page about its parts
    # The page of who pays checks this with the code, so the server cannot give it another address.
    code.verify(code_message(service.ledger.address, b"", ore.public_key), base64.b64decode(seen["said"]))
    request = service.supplier_page.about_bill(token, line["id"], 500_00, ore.public_key)
    service.supplier_page.signed_bill(token, request["id"], key.public_key, sign(key, request))
    assert create_app(service).test_client().get(f"/api/wallet/{first}").json["key"] == line["key"]
    second = ask(service, f"part/{line['key']}", address=ore.public_key, code=other.raw_public_key().hex())
    assert make(service, second, other, mine) == {"tx": ""}
    assert hand_on(service, line, ore, mine.public_key, 300_00) == {"tx": ""}
    later = time.time() + 60 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    service.recover()
    assert [service.ledger.holds(who.public_key) for who in (ore, mine, key)] == [200_00, 300_00, 500_00]


def test_only_the_code_in_the_link_and_the_wallet_itself_can_answer(service, people):
    file_id, token, _ = bill(service, people)
    line, code = people.lines(file_id)[0], Keypair.random()
    link = ask(service, f"supplier/{token}", line=line["id"], code=code.raw_public_key().hex())
    assert "does not come from the link" in make(service, link, Keypair.random())["problem"]
    assert "signature" in make(service, link, code, signs=Keypair.random())["problem"]
    assert service.supplier_page.wallet(link)["address"] == ""
    assert make(service, link, code) == {"tx": ""}
    assert make(service, link, code)["problem"] == "This link has been used."


def test_a_link_is_only_for_who_pays_with_the_bill_and_only_so_many(service, people):
    file_id, token, key = bill(service, people)
    line, code = people.lines(file_id)[0], Keypair.random().raw_public_key().hex()
    paid = people.pay_file(pain([(STEEL, "Steel Ltd", "10.00", "INV-1")], msg="M2"))
    assert "does not wait" in ask(service, f"supplier/{token}", line=people.lines(paid)[0]["id"], code=code)
    assert "not readable" in ask(service, f"supplier/{token}", line=line["id"], code="zz")
    own = pass_on(service, token, key, line["id"], cents=100_00)
    assert "Only a company" in ask(service, f"part/{line['key']}", address=Keypair.random().public_key, code=code)
    links = [ask(service, f"part/{line['key']}", address=own, code=code) for _ in range(20)]
    assert len(set(links)) == 20
    assert "20 such links already" in ask(service, f"supplier/{token}", line=line["id"], code=code)


def test_a_link_ends_after_a_month(service, people, monkeypatch):
    file_id, token, _ = bill(service, people)
    code = Keypair.random()
    link = ask(service, f"supplier/{token}", line=people.lines(file_id)[0]["id"], code=code.raw_public_key().hex())
    later = time.time() + 31 * DAY
    monkeypatch.setattr(time, "time", lambda: later)
    assert "no longer valid" in make(service, link, code)["problem"]
    with pytest.raises(Problem, match="no longer valid"):
        service.supplier_page.wallet("of nobody")


def test_a_wallet_that_accepts_the_money_already_signs_nothing_more(service, people):
    file_id, token, _ = bill(service, people)
    code, key = Keypair.random(), Keypair.random()
    service.ledger._do_accept_token(None, "", key.public_key)
    link = ask(service, f"supplier/{token}", line=people.lines(file_id)[0]["id"], code=code.raw_public_key().hex())
    assert make(service, link, code, key) == {"done": True}
    assert service.supplier_page.wallet(link)["address"] == key.public_key


def test_a_bill_with_an_hour_is_paid_from_that_hour(service, people, monkeypatch):
    now = 1_800_000_000  # 15 January 2027, 08:00 UTC
    monkeypatch.setattr(time, "time", lambda: now)
    data = pain([(STEEL, "Steel Ltd", "10.00", "INV-7")], version="09").replace(
        b"<Dt>2026-01-02</Dt>", b"<DtTm>2027-01-15T10:00:00+01:00</DtTm>"
    )
    file_id = people.pay_file(data)
    assert people.lines(file_id)[0]["date"] == "2027-01-15T09:00:00" and people.states(file_id) == [("batched", None)]
    monkeypatch.setattr(time, "time", lambda: now + 3599)
    service.recover()
    assert people.states(file_id) == [("batched", None)]
    monkeypatch.setattr(time, "time", lambda: now + 3600)
    service.recover()
    assert people.states(file_id) == [("paid", None)]
