"""What every part of the payment core shares."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar

from .ledger import Ledger, LedgerDown, LedgerRefused

if TYPE_CHECKING:
    from .store import Store

T = TypeVar("T")

DAY = 86400


class Problem(ValueError):
    """Something the person can understand and act on."""


@dataclass(frozen=True)
class Company:
    id: str
    name: str
    account: str
    currency: str
    limit_cents: int
    salt: bytes


@dataclass
class Shared:
    """What every part gets: where things are written down, the ledger, and whose money it is."""

    store: Store
    ledger: Ledger
    company: Company
    wait_seconds: int = 60  # how long to wait for the ledger to confirm
    # Only one may send at a time, because the sending account has one sequence number.
    one_at_a_time: threading.RLock = field(default_factory=threading.RLock)


class Part:
    def __init__(self, shared: Shared) -> None:
        self.shared, self.store, self.ledger, self.company = shared, shared.store, shared.ledger, shared.company


def ask_ledger(call: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Turn ledger errors into messages for people."""
    try:
        return call(*args, **kwargs)
    except LedgerRefused as e:
        raise Problem(f"The ledger refused: {e}") from e
    except LedgerDown as e:
        raise Problem(f"The ledger cannot be reached now. Nothing was changed. {e}") from e
