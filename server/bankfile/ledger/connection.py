"""What the parts of the real ledger use of each other: signatures.py, opening.py, receiver.py and soroban.py, which fills it in."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import Ledger

if TYPE_CHECKING:
    from concurrent.futures import ThreadPoolExecutor

    from stellar_sdk import SorobanServer


class Connection(Ledger):
    state: dict[str, Any]  # what stellar.json holds: the contract, the token and how far the opening came
    wanted: str
    wasm: Path
    window: int
    change_wait: int
    opening: int  # cents that a new account gets of our own test money
    rpc: SorobanServer
    _pool: ThreadPoolExecutor
    _opening: AbstractContextManager
    if TYPE_CHECKING:  # who defines them: opening.py and soroban.py
        receipt: Callable
        latest_ledger: Callable
        _account: Callable
        _call: Callable
        _confirmed: Callable
        _events: Callable
        _fund: Callable
        _invoke: Callable
        _key: Callable
        _pay_arguments: Callable
        _refusal: Callable
        _save: Callable
        _sign: Callable
        _sign_plain: Callable
        _simulate: Callable
