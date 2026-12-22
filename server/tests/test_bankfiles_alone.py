"""The bank file package on its own: no server, no ledger library, and the example in its README."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import bankfiles
from bankfiles import statement, xmlsafe

HERE = Path(__file__).parent
PACKAGE = Path(bankfiles.__file__).parent
AT = "2026-12-22T10:00:00Z"


def sample():
    return bankfiles.read((HERE / "samples/three-suppliers.xml").read_bytes())


def test_the_package_loads_without_the_server_or_a_ledger_library():
    code = (
        "import sys, bankfiles; from bankfiles import pain001, table, table_writer, statement, values;"
        "bad = {'bankfile', 'stellar_sdk', 'flask', 'requests'} & set(sys.modules); sys.exit(str(bad) if bad else 0)"
    )
    subprocess.run([sys.executable, "-c", code], cwd=PACKAGE.parent, check=True)


def test_the_example_in_the_readme_runs(tmp_path):
    example = re.search(r"```python\n(.*?)```", (PACKAGE / "README.md").read_text(), re.S)[1]
    (tmp_path / "payments.xml").write_bytes((HERE / "samples/three-suppliers.xml").read_bytes())
    subprocess.run(
        [sys.executable, "-c", example], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(PACKAGE.parent)}, check=True
    )
    root = xmlsafe.read((tmp_path / "statement.xml").read_bytes())
    assert xmlsafe.schema_errors(root, statement.CAMT) == []
    assert len(root.findall(".//{*}Ntry")) == len(sample().lines)


def test_a_statement_gives_back_the_words_of_the_file():
    file = sample()
    moves = [statement.payment(file, line, "tx", AT) for line in file.lines] + [
        statement.deposit(500, "in", AT, "Buyer", "RF18 5390 0754 7034")
    ]
    closing = 500 - sum(m["cents"] for m in moves[:-1])
    root = xmlsafe.read(
        statement.bank_statement(1, "DE89370400440532013000", "EUR", 0, closing, moves, AT, "test", "me")
    )
    assert [e.text for e in root.iterfind(".//{*}EndToEndId")][:-1] == [line.end_to_end_id for line in file.lines]
    assert [e.text for e in root.iterfind(".//{*}Ntry/{*}Amt")][-1] == "5.00"
    assert root.findtext(".//{*}CdtrRefInf/{*}Ref") == "RF18539007547034"
    assert len({e.text for e in root.iterfind(".//{*}NtryRef")}) == len(moves)


def test_a_statement_that_does_not_add_up_is_not_written():
    file = sample()
    with pytest.raises(statement.NotBalanced):
        statement.bank_statement(
            1, "x", "EUR", 0, 0, [statement.payment(file, file.lines[0], "tx", AT)], AT, "test", "me"
        )


def test_a_line_without_a_plain_amount_is_not_booked():
    file = sample()
    file.lines[0].amount_text = "1,50"
    with pytest.raises(ValueError, match="whole cents"):
        statement.payment(file, file.lines[0], "tx", AT)


def test_salaries_are_booked_as_one_total():
    file = sample()
    for line in file.lines:
        line.salary = True
    moves = [statement.payment(file, line, "tx", AT) for line in file.lines]
    xml = statement.bank_statement(
        1, "DE89370400440532013000", "EUR", 0, -sum(m["cents"] for m in moves), moves, AT, "test", "me"
    )
    root = xmlsafe.read(xml)
    assert len(root.findall(".//{*}Ntry")) == 1
    assert not any(line.name.encode() in xml for line in file.lines)
