import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

from helpers import BOLT, OWN, STEEL, People

from bankfile.ledger.practice import PracticeLedger
from bankfile.service import Company, Service
from bankfile.store import Store

COMPANY = Company("c1", "Us", OWN, "EUR", 100_000, b"s" * 32)


@pytest.fixture
def service(tmp_path):
    return Service(Store(tmp_path / "db"), PracticeLedger(tmp_path / "ledger", change_wait=1), COMPANY, wait_seconds=2)


@pytest.fixture
def people(service):
    """An open account with 10000.00 and two linked suppliers."""
    people = People(service)
    service.people.open_account("ben")
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service.suppliers.of_account(account, name)
        people.enrol(account)
    return people
