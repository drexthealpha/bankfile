"""Salaries are refused: everybody could read their amounts on the ledger."""

import pytest
from helpers import BOLT, STEEL, pain

SALA = b"<CtgyPurp><Cd>SALA</Cd></CtgyPurp>"
MARKS = {
    "the whole block": (b"<PmtMtd>TRF</PmtMtd>", b"<PmtMtd>TRF</PmtMtd><PmtTpInf>" + SALA + b"</PmtTpInf>"),
    "one payment": (b"</PmtId>", b"</PmtId><PmtTpInf>" + SALA + b"</PmtTpInf>"),
    "its purpose": (b"<RmtInf>", b"<Purp><Cd>SALA</Cd></Purp><RmtInf>"),
}


@pytest.mark.parametrize("mark", MARKS)
def test_a_salary_is_refused_wherever_the_file_marks_it(people, mark):
    data = pain([(BOLT, "Anna", "325.00", "INV-9")], msg="S1").replace(*MARKS[mark])
    file_id = people.service.files.upload("ana", "s.xml", data)
    assert people.states(file_id) == [("refused", None)]
    assert "Pay it at your bank" in people.lines(file_id)[0]["reason"]


def test_an_invoice_in_the_same_file_is_still_paid(people):
    data = pain([(BOLT, "Anna", "325.00", "INV-9"), (STEEL, "Steel Ltd", "10.00", "INV-10")], msg="S1")
    old, new = MARKS["one payment"]
    file_id = people.service.files.upload("ana", "s.xml", data.replace(old, new, 1))
    assert people.states(file_id) == [("refused", None), ("ready", None)]


def test_a_payment_with_another_purpose_is_no_salary(people):
    old, new = MARKS["its purpose"]
    data = pain([(BOLT, "Bolt SA", "10.00", "INV-9")], msg="S1").replace(old, new.replace(b"SALA", b"SUPP"))
    assert people.states(people.service.files.upload("ana", "s.xml", data)) == [("ready", None)]
