"""What every part of the payment core shares."""

from dataclasses import dataclass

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
    no_backup_cents: int = 10_000  # the most that may build up in a supplier's wallet that has no backup
