import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

from bankfile.ledger.practice import PracticeLedger  # noqa: E402
from bankfile.service import Company, Service  # noqa: E402
from bankfile.store import Store  # noqa: E402
from helpers import BOLT, OWN, STEEL, People  # noqa: E402

COMPANY = Company("c1", "Us", OWN, "EUR", 100_000, b"s" * 32)


@pytest.fixture
def service(tmp_path):
    return Service(Store(tmp_path / "db"), PracticeLedger(tmp_path / "ledger", change_wait=1), COMPANY, wait_seconds=2)


@pytest.fixture
def people(service):
    """An open account with 10000.00 and two linked suppliers."""
    people = People(service)
    service.open_account("ben")
    for account, name in ((STEEL, "Steel Ltd"), (BOLT, "Bolt SA")):
        service._supplier_of(account, name)
        people.enrol(account)
    return people
