"""Customers pay invoices: the reference travels from the payment page to the statement, and nothing a stranger sends does harm."""

import pytest
from helpers import BOLT, STEEL, pain
from lxml import etree
from stellar_sdk import StrKey

from bankfile import rules
from bankfile.references import pack, unpack
from bankfile.service import Problem
from bankfile.web import create_app

RF = "RF18539007547034"
PAYER = "GAAZI4TCR3TY5OJHCTJC2A4QSY6CJWJH5IAJTGKIN2ER7LBNVKOCCWN7"


def credits(service):
    """[(amount, free text, creditor reference, payer)] of the next statement."""
    number = service.books.make_statement("ana")
    root = etree.fromstring(service.store.one("SELECT xml FROM statements WHERE id=?", number)["xml"])
    return [
        (
            e.findtext("{*}Amt"),
            e.findtext(".//{*}Ustrd"),
            e.findtext(".//{*}CdtrRefInf/{*}Ref"),
            e.findtext(".//{*}Dbtr/{*}Nm"),
        )
        for e in root.iter("{*}Ntry")
        if e.findtext("{*}CdtDbtInd") == "CRDT"
    ]


@pytest.mark.parametrize(
    "text, found",
    [
        (RF, RF),
        ("rf18 5390 0754 7034", RF),
        ("RF18539007547043", ""),
        ("RF19539007547034", ""),
        ("INV-7", ""),
        ("", ""),
        ("RF1853900754703400000000000", ""),
        ("RF18539007547034 thanks", ""),
    ],
)
def test_only_a_reference_with_right_check_digits_counts(text, found):
    assert rules.creditor_reference(text) == found


def test_the_reference_reaches_the_statement_in_both_fields(people):
    people.service.ledger.deposit(10_000, PAYER, "rf18 5390 0754 7034")
    assert credits(people.service) == [("100.00", RF, RF, PAYER)]


@pytest.mark.parametrize(
    "memo, text",
    [
        ("", None),
        ("RF18539007547043", "RF18539007547043"),
        ("for the chairs", "for the chairs"),
        ("12", "12"),
        ("bad\x00\x1b[31m\u202e<x>&", "bad [31m <x>&"),
        ("\x07", None),
        ("\ufffd", "\ufffd"),
    ],
)
def test_anything_else_is_listed_but_never_as_a_reference(people, memo, text):
    people.service.ledger.deposit(10_000, PAYER, memo)
    assert credits(people.service) == [("100.00", text, None, PAYER)]


def test_paid_twice_is_listed_twice_and_only_once_each(people):
    for _ in range(2):
        people.service.ledger.deposit(10_000, PAYER, RF)
    people.service.receiving.receive()
    people.service.receiving.receive()
    assert credits(people.service) == [("100.00", RF, RF, PAYER)] * 2
    with pytest.raises(Problem, match="Nothing has moved"):
        people.service.books.make_statement("ana")


def test_parts_of_a_cent_cannot_stop_the_statement(people):
    """Anyone can send a thousandth of a cent. Before, two such halves made every later statement impossible."""
    for _ in range(3):
        people.service.ledger.deposit(0, PAYER, RF, parts=50_000)
    assert credits(people.service) == [("0.01", "Parts of a cent added up", None, None)]
    people.service.ledger.deposit(9_999, PAYER, RF, parts=99_999)
    assert credits(people.service) == [("99.99", RF, RF, PAYER), ("0.01", "Parts of a cent added up", None, None)]


def test_a_payment_between_the_two_questions_is_picked_up(people):
    ledger, balance = people.service.ledger, people.service.ledger.balance
    ledger.deposit(500, PAYER, RF)

    def late():
        ledger.balance = balance
        ledger.deposit(700, PAYER, "late")
        return balance()

    ledger.balance = late
    assert [c[0] for c in credits(people.service)] == ["5.00", "7.00"]


def test_money_in_and_out_share_one_statement(people):
    people.pay_file(pain([(STEEL, "Steel", "250.00", "INV-7")]))
    people.service.ledger.deposit(10_000, PAYER, RF)
    assert credits(people.service) == [("100.00", RF, RF, PAYER)]
    row = people.service.store.one("SELECT * FROM statements")
    assert (row["opening"], row["closing"]) == (1_000_000, 985_000)


def test_the_payment_page_needs_no_sign_in_and_catches_typing_mistakes(people):
    client = create_app(people.service).test_client()
    page = client.get("/api/pay", query_string={"reference": "rf18 5390 0754 7034", "amount": "1250"}).json
    ledger, raw = people.service.ledger, StrKey.decode_muxed_contract(page["address"])
    assert (raw[:32], unpack(int.from_bytes(raw[32:]))) == (StrKey.decode_contract(ledger.address), RF)
    assert (page["amount"], page["asset"]) == ("1250.00", ledger.asset)
    ledger.play_customer(125_000, page["address"])
    assert credits(people.service)[0][:3] == ("1250.00", RF, RF)
    assert page["sure"]
    for reference, amount, words in (
        (RF[:-1] + "5", "1", "typing mistake"),
        (RF, "1.005", "at most two"),
        (RF, "0", "plain number"),
        ("INV/2026/0000001", "1", "does not fit in an address"),
        ("Größe", "1", "does not fit in an address"),
        ("", "5", "printed on the invoice"),
        ("<script>", "x", "does not fit in an address"),
    ):
        page = client.get("/api/pay", query_string={"reference": reference, "amount": amount})
        assert page.status_code == 400 and words in page.json["problem"] and "link" not in page.json
    assert not client.get("/api/pay?reference=INV-7&amount=5").json["sure"]
    assert client.get("/api/statements").status_code == 401


@pytest.mark.parametrize(
    "reference",
    [
        "",
        "0",
        "007",
        "INV-2026/041",
        RF,
        "RF712348231",
        "9" * 18,
        "RF941234567890123456",
        "Z" * 12,
        "OPENING",
        "INV/2026/00001",
        "INV-2026-000417",
        "ZZZZZ/9999/999999",
    ],
)
def test_an_address_holds_the_reference_itself(reference):
    reference = rules.creditor_reference(reference) or reference
    assert pack(reference) < 2**64 and unpack(pack(reference)) == reference


def test_any_number_can_be_read_and_no_two_references_share_one():
    numbers = [*range(0, 2**64, 2**64 // 5_000), 2**64 - 1]
    read = [unpack(n) for n in numbers]
    assert all(pack(text) == n for n, text in zip(numbers, read) if text and not text.startswith("RF0"))
    assert pack("X" * 13) is pack("a b") is None


def test_an_older_database_gets_the_new_columns(tmp_path):
    import sqlite3

    from bankfile.store import Store

    old = sqlite3.connect(tmp_path / "db")
    old.execute(
        "CREATE TABLE movements(id INTEGER PRIMARY KEY, kind TEXT, cents INTEGER, line_id INTEGER, tx TEXT, event TEXT, at TEXT, statement_id INTEGER)"
    )
    old.execute("INSERT INTO movements VALUES(1,'deposit',5,NULL,'t','e','2026-01-01',NULL)")
    old.commit()
    old.close()
    for _ in range(2):
        assert tuple(Store(tmp_path / "db").one("SELECT payer, memo FROM movements")) == ("", "")


def waits_for_the_customer(service, people):
    """Two approved bills of today, 250.00 and 730.50, in an account that holds 100.00."""
    service.ledger.db.execute("UPDATE received SET units=? WHERE id=1", (100_00 * 100_000,))
    service.ledger.opening = 100_00
    return people.pay_file(pain([(STEEL, "Steel", "250.00", "INV-7"), (BOLT, "Bolt", "730.50", "B-8")]))


def test_one_payment_of_the_customer_pays_the_approved_bills_too(service, people):
    bills = waits_for_the_customer(service, people)
    assert people.states(bills) == [("batched", None)] * 2
    assert "as soon as a customer pays" in service.store.one("SELECT problem FROM batches")["problem"]
    along = service.paying.with_customer(1200_00)
    assert [line.cents for _, lines, _ in along for line in lines] == [250_00, 730_50]
    tx = service.ledger.play_customer(1200_00, service.receiving.payment_request(RF, "1200")[2], along)
    service.recover()
    service.recover()  # what was seen is not written down again
    assert [(line["state"], line["tx"]) for line in people.lines(bills)] == [("paid", tx)] * 2
    assert service.ledger.balance() == 100_00 + 1200_00 - 980_50
    assert credits(service) == [("1200.00", RF, RF, service.store.one("SELECT payer FROM movements")["payer"])]
    row = service.store.one("SELECT * FROM statements")
    assert (row["opening"], row["closing"]) == (100_00, service.ledger.balance())


def test_the_customer_pays_its_invoice_alone_when_a_bill_cannot_go_along(service, people):
    bills = waits_for_the_customer(service, people)
    assert service.paying.with_customer(880_49) == []  # one cent short
    along, address = service.paying.with_customer(880_50), service.receiving.payment_request(RF, "880.50")[2]
    people.signs("ben", "cancel", service.store.one("SELECT id FROM batches")["id"])
    service.ledger.play_customer(880_50, address, along)
    service.recover()
    assert service.ledger.balance() == 980_50 and "paid" not in [state for state, _ in people.states(bills)]


def test_bills_wait_for_a_plain_payment_too(service, people):
    bills = waits_for_the_customer(service, people)
    service.recover()
    assert people.states(bills) == [("batched", None)] * 2
    service.ledger.deposit(200_00, PAYER, RF)
    service.recover()
    assert people.states(bills) == [("paid", None), ("batched", None)]  # what there is money for is paid
    service.ledger.deposit(900_00, PAYER, RF)
    service.recover()
    assert people.states(bills) == [("paid", None)] * 2


def test_the_page_asks_a_wallet_to_sign(service, people):
    waits_for_the_customer(service, people)
    asked = []
    service.ledger.ask_customer = lambda *what: asked.append(what) or ("XDR", 2)
    client = create_app(service).test_client()
    said = {"reference": RF, "amount": "1200", "wallet": PAYER}
    assert client.post("/api/pay", json=said).json == {"transaction": "XDR", "bills": 2}
    ((wallet, cents, _, bills),) = asked
    assert (wallet, cents, len(bills)) == (PAYER, 1200_00, 1)
    for wrong in ({"wallet": "G123"}, {"amount": "0"}, {"reference": ""}):
        assert client.post("/api/pay", json=said | wrong).status_code == 400
