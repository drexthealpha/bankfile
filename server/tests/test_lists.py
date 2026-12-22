"""CSV and Excel lists through the core and the screens, and the same invoice in two kinds of file."""

import pytest
from helpers import BOLT, STEEL, pain

from bankfile.service import Problem
from bankfile.web import create_app
from bankfiles import table

HEAD = "Supplier name;IBAN;Invoice number;Amount;Currency"
TWO_NUMBERS = "SI2612-0002 - BOLT88"
ANSWERS = ({"name": 0, "supplier": 1, "reference": 2, "amount": 3, "currency": 4}, 1, {"decimal": ","})


def sheet(*rows):
    """rows: (iban, name, amount, reference), written the way a European spreadsheet saves CSV."""
    return "\r\n".join([HEAD] + [f"{n};{i};{r};{a.replace('.', ',')};EUR" for i, n, a, r in rows]).encode()


def upload_list(service, *rows, name="list.csv"):
    file_id = service.upload("ana", name, sheet(*rows))
    if service.store.one("SELECT state FROM files WHERE id=?", file_id)["state"] == "columns":
        service.confirm_columns("ana", file_id, *ANSWERS)
    return file_id


def approve(service, people, file_id):
    people.signs("ben", "approve", service.make_batch("ana", file_id))


def test_a_list_waits_for_its_columns_once_per_header_row(service, people):
    data = sheet((BOLT, "Bolt", "7.30", "B-1"))
    first = service.upload("ana", "a.csv", data)
    assert service.store.one("SELECT state FROM files")["state"] == "columns" and people.lines(first) == []
    assert service.upload("ana", "a.csv", data) == first  # the same file is not blocked
    with pytest.raises(table.NeedsMapping):
        service.confirm_columns("ana", first, *ANSWERS[:2], {})
    service.confirm_columns("ana", first, *ANSWERS)
    assert people.states(first) == [("ready", None)] and people.lines(first)[0]["cents"] == 730
    second = service.upload("ana", "b.csv", sheet((BOLT, "Bolt", "1.10", "B-2")))
    assert people.states(second) == [("ready", None)]


def test_a_file_may_come_again_until_something_was_paid(service, people):
    row = (BOLT, "Bolt", "7.30", "B-1")
    first = upload_list(service, row)
    again = upload_list(service, row)
    assert again != first and people.states(first) == [("refused", None)] and people.states(again) == [("ready", None)]
    refused = service.upload("ana", "x.xml", pain([row], total="1"))
    assert service.upload("ana", "x.xml", pain([row], total="1")) != refused
    approve(service, people, again)
    with pytest.raises(Problem, match="already uploaded"):
        upload_list(service, row)


def test_a_list_line_without_an_invoice_number_is_held_until_typed(service, people):
    file_id = upload_list(service, (BOLT, "Bolt", "7.30", ""))
    assert people.states(file_id) == [("held", "reference")]
    service.set_references("ana", people.lines(file_id)[0]["id"], [("B-9", "")])
    assert people.states(file_id) == [("ready", None)]


def test_the_list_comes_back_with_results(service, people):
    rows = [(BOLT, "Bolt", "7.30", "B-1"), (STEEL, "Steel", "9.00", "")]
    file_id = upload_list(service, *rows)
    approve(service, people, file_id)
    name, back = service.table_with_results(file_id)
    original, lines = sheet(*rows).decode().split("\r\n"), back.decode().split("\r\n")
    assert name == "list.csv" and all(new.startswith(old) for old, new in zip(original, lines))
    assert lines[0].endswith("Status;Date;Receipt")
    paid = people.lines(file_id)[0]
    assert "Paid" in lines[1] and lines[1].endswith(paid["tx"]) and "Held. There is no invoice reference" in lines[2]


@pytest.mark.parametrize(
    "bank_text, list_text", [("BOLT/88", "bolt-88"), (TWO_NUMBERS, "BOLT/88"), (TWO_NUMBERS, "SI2612-0002")]
)
@pytest.mark.parametrize("bank_first", [True, False])
@pytest.mark.parametrize("typed", ["BOLT88", "SI2612-0002"])
def test_the_same_invoice_in_a_bank_file_and_a_list_is_paid_once(
    service, people, bank_text, list_text, bank_first, typed
):
    def bank():
        file_id = service.upload("ana", "a.xml", pain([(BOLT, "Bolt", "730.50", bank_text)]))
        line = people.lines(file_id)[0]
        if line["hold"] == "many":  # the clerk must choose one of the two numbers
            service.set_references("ana", line["id"], [(typed, "")])
        return file_id

    def listed():
        return upload_list(service, (BOLT, "Bolt", "730.50", list_text))

    first, second = (bank, listed) if bank_first else (listed, bank)
    approve(service, people, first())
    held = second()
    assert people.states(held)[0][0] == "held"
    with pytest.raises(Problem, match="No line"):
        service.make_batch("ana", held)
    service.recover()
    assert service.ledger.balance() == 1_000_000 - 73_050
    line = people.lines(held)[0]
    assert line["hold"] in ("repeat", "doubt", "many")  # and only an approver can release it


def test_the_column_screen(service, people):
    """The clerk's way through the page itself, with a separator question on the way."""
    import re

    from bankfile.web import hash_password

    service.store.run("UPDATE users SET password=? WHERE name='ana'", hash_password("pw"))
    web = create_app(service).test_client()
    web.post("/login", data={"name": "ana", "password": "pw"})
    csrf = re.search(r'data-csrf="([^"]+)"', web.get("/").text)[1]
    service.upload("ana", "a.csv", sheet((BOLT, "Bolt", "1250.50", "B-1")))
    assert "say which column is which" in web.get("/files/1").text
    page = web.get("/files/1/columns").text
    fields = {
        n: re.search(rf'name="{n}".*?</select>', page, re.S)[0]
        for n in ("supplier", "amount", "reference", "currency_column")
    }
    form = {n: (re.search(r'value="(\d+)" selected', html) or [0, ""])[1] for n, html in fields.items()}
    assert form == {"supplier": "1", "amount": "3", "reference": "2", "currency_column": "4"}
    asked = web.post("/files/1/columns", data=form | {"csrf": csrf, "header_row": "1"})
    assert asked.status_code == 200 and "point or a comma" in asked.text
    web.post("/files/1/columns", data=form | {"csrf": csrf, "header_row": "1", "decimal": ","})
    assert people.lines(1)[0]["cents"] == 125_050
    assert web.get("/files/1/results").data.startswith(HEAD.encode())
    web.post("/files/1/columns/again", data={"csrf": csrf})
    assert people.lines(1) == [] and web.get("/files/1/columns").status_code == 200
