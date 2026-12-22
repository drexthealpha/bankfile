"""The small payment interface. `practice` is a local test double, `soroban` is the real contract."""
import hashlib
from dataclasses import dataclass


class LedgerRefused(Exception):
    """The contract said no. The text is safe to show to a clerk; `name` is the contract's own error name."""

    def __init__(self, text, name=""):
        super().__init__(text)
        self.name = name


class LedgerDown(Exception):
    """The ledger cannot be reached, or did not answer clearly. Nothing may be concluded from it."""


@dataclass(frozen=True)
class PayLine:
    keys: tuple  # one per invoice; all of them must be unused when there are several
    seq: int
    payee: bytes
    cents: int
    address: str


@dataclass(frozen=True)
class Prepared:
    """A signed transaction, complete before it is sent, so it can be stored first and sent again unchanged."""
    tx: str
    body: str
    valid_until: int


@dataclass(frozen=True)
class Paid:
    total: int  # cents
    count: int
    last_seq: int
    joined: int = 1  # invoices in the first payment; above 1 `total` is shared with the other keys

    def covers(self, line) -> bool:
        """Whether the ledger shows this line's payment on this key, and not a payment by another kind of line."""
        return self.last_seq >= line.seq and (line.seq > 1 or self.joined == len(line.keys))


@dataclass(frozen=True)
class BatchView:
    total: int  # cents
    count: int
    expires: int
    approvers: tuple
    live: bool  # neither cancelled nor expired


@dataclass(frozen=True)
class Change:
    new: str
    by: str
    ready_at: int | None  # None: a second approver must agree first


class Ledger:
    """What the server needs from the ledger. An operation is a JSON-able dict that travels through signing.

    draft -> payload (what the person signs) -> add_signature -> prepare -> send -> outcome
    People sign sha256(payload) with their own Stellar key. The server never sees that key.
    """
    label = ""
    practice = False

    def is_open(self) -> bool: raise NotImplementedError
    def open_account(self, approvers, limit_cents) -> None: raise NotImplementedError
    def opening_cents(self) -> int: raise NotImplementedError
    def explorer(self, tx) -> str: return ""

    # People sign: actions are approve, repeat, cancel, pause, resume, link, request_change, cancel_change, accept_token
    def draft(self, action, signers, **args) -> dict: raise NotImplementedError
    def payload(self, operation, signer) -> bytes: raise NotImplementedError
    def unsigned_entry(self, operation, signer) -> str: raise NotImplementedError  # for contract wallets (C...)
    def add_signature(self, operation, signer, signature: bytes) -> dict: raise NotImplementedError
    def prepare(self, operation) -> Prepared: raise NotImplementedError

    # The server sends: nobody signs, the contract checks the approval
    def batch_root(self, lines) -> bytes: raise NotImplementedError
    def prepare_pay(self, root, lines, batch) -> Prepared: raise NotImplementedError
    def prepare_apply_change(self, payee) -> Prepared: raise NotImplementedError
    def send(self, prepared) -> None: raise NotImplementedError

    def outcome(self, prepared) -> str:
        """'done', 'failed', 'unknown', or 'dead' when it was never included and never can be."""
        raise NotImplementedError

    # Reading
    def paid(self, key) -> Paid: raise NotImplementedError
    def payee(self, payee) -> str | None: raise NotImplementedError
    def batch(self, root) -> BatchView | None: raise NotImplementedError
    def change(self, payee) -> Change | None: raise NotImplementedError
    def paused(self) -> bool: raise NotImplementedError
    def balance(self) -> int: raise NotImplementedError
    def find_payment(self, payee, key, seq) -> str: raise NotImplementedError  # transaction, "" when no longer listed
    def deposits(self, cursor) -> tuple: raise NotImplementedError  # ([(event id, cents, tx)], new cursor)

    def needs_token(self, address) -> bool:
        """True when the address must first accept the token (a trustline) before it can be paid."""
        return False

    def paid_many(self, keys) -> dict: return {k: self.paid(k) for k in keys}
    def payee_many(self, payees) -> dict: return {p: self.payee(p) for p in payees}


def signed_digest(payload: bytes) -> bytes:
    return hashlib.sha256(payload).digest()
