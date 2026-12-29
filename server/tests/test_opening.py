"""What a start does when the network has changed since the last one. No network here; test_testnet.py does it for real."""

from types import SimpleNamespace

import pytest
from stellar_sdk import Keypair

from bankfile.ledger import LedgerDown, Prepared
from bankfile.ledger.soroban import SorobanLedger
from bankfile.ledger.testnet import LUMEN
from bankfile.sending import ENOUGH_FOR, LOW


@pytest.fixture
def ledger(tmp_path):
    (tmp_path / "code.wasm").write_bytes(b"code")
    made = SorobanLedger(tmp_path, tmp_path / "code.wasm")
    made.ran = []

    def run(key, build, tell=None, **how):
        made.ran.append(how)
        if tell:
            tell(9 * LUMEN)
        return Prepared("t", "", 0, 7 * LUMEN)

    made._run = run
    return made


@pytest.mark.parametrize(
    "live_until, state, words",
    [
        (900_000, "live", "used as it is"),
        (0, "asleep", "Waking it up: done, for 7.00"),
        (100_010, "asleep", "Waking"),
        (None, "missing", "Uploading it: done, for 7.00 free test lumens"),
    ],
)
def test_the_code_is_used_woken_or_uploaded(ledger, capsys, live_until, state, words):
    entries = [] if live_until is None else [SimpleNamespace(live_until_ledger=live_until)]
    ledger._call = lambda *_: SimpleNamespace(entries=entries, latest_ledger=100_000)
    assert ledger.code_state(b"\0" * 32) == state
    ledger._put_code(Keypair.random())
    printed = capsys.readouterr().out
    assert words in ledger.progress and words in printed
    assert ("Today's price is at most 9.00 free test lumens" in printed) == (state != "live")  # said before it is paid
    assert len(ledger.ran) == (state != "live")


def test_enough_test_accounts_are_made_for_a_dear_step(ledger):
    ledger._fund = lambda address: None
    ledger.top_up("G", 25_000 * LUMEN)
    assert len(ledger.ran) == 3
    with pytest.raises(
        LedgerDown, match="too dear today. This step needs 1000000 more .* at most 100000. Nothing was paid"
    ):
        ledger.top_up("G", 10**6 * LUMEN)


def test_the_fee_account_is_refilled_before_it_is_empty(service, people, capsys):
    ledger, refills = service.ledger, []
    ledger.fee_money, ledger.refill = lambda: LOW - 1, lambda: refills.append(1)
    service.recover()
    assert refills == [1]
    ledger.fee_money = lambda: LOW * 2
    service.recover()
    assert refills == [1]
    ledger.charged = lambda tx: LOW // ENOUGH_FOR * 3  # prices jumped: the same money no longer lasts for ten payments
    service.sending.note_fee("payment", "tx")
    service.recover()
    assert refills == [1, 1] and service.sending.fee_report()["low"]

    def closed():
        raise LedgerDown("friendbot is closed.")

    ledger.refill = closed
    service.recover()  # payments go on, and the warning is plain
    assert "WARNING: only 1000 lumens are left for network fees" in capsys.readouterr().out


@pytest.mark.parametrize(
    "said, asked",
    [
        ([None], 1),
        (["HostError: Error(Contract, #7)", None], 1),  # the contract's own no counts at once
        (["HostError: Error(Storage, MissingValue)", None], 2),  # a node that is behind: ask again
        (["HostError: Error(Auth, InvalidAction)"] * 2, 2),
    ],
)
def test_a_no_without_the_contracts_reason_is_asked_twice(ledger, monkeypatch, said, asked):
    monkeypatch.setattr("bankfile.ledger.soroban.time.sleep", lambda seconds: None)
    answers = iter([SimpleNamespace(error=error) for error in said])
    heard = []
    ledger._call = lambda *_: heard.append(next(answers)) or heard[-1]
    assert ledger._try_out("envelope").error == said[asked - 1]
    assert len(heard) == asked
