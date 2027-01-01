"""The small payment interface. `practice` is a local test double, `soroban` is the real contract."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any


class LedgerRefused(Exception):
    """The contract said no. The text is safe to show to a clerk; `name` and `code` are the contract's own error."""

    def __init__(self, text: str, name: str = "", code: int = 0) -> None:
        super().__init__(text)
        self.name, self.code = name, code


class LedgerDown(Exception):
    """The ledger cannot be reached, or did not answer clearly. Nothing may be concluded from it."""


@dataclass(frozen=True)
class PayLine:
    keys: tuple  # one per invoice; all of them must be unused when there are several
    seq: int
    payee: bytes
    cents: int
    address: str
    due: int = 0  # not paid before this second


@dataclass(frozen=True)
class Prepared:
    """A signed transaction, complete before it is sent, so it can be stored first and sent again unchanged."""

    tx: str
    body: str
    valid_until: int
    fee: int = 0  # the most it can cost, in stroops


@dataclass(frozen=True)
class Receipt:
    value: object  # what the contract returned
    ledger: int


@dataclass(frozen=True)
class Received:
    """Money that came in. Anyone can send, so nothing in it may be trusted except the sum and the payer's address."""

    event: str
    units: int  # of the token, UNITS_PER_CENT to a cent
    tx: str
    payer: str = ""  # Stellar address, "" for new money from the issuer
    memo: str = ""  # the payment reference in the address that was paid
    at: str = ""  # when the ledger closed, as YYYY-MM-DDTHH:MM:SS


@dataclass(frozen=True)
class Paid:
    total: int  # cents
    count: int
    last_seq: int
    joined: int = 1  # invoices in the first payment; above 1 `total` is shared with the other keys

    def covers(self, line: PayLine) -> bool:
        """Whether the ledger shows this line's payment on this key, and not a payment by another kind of line."""
        return self.last_seq >= line.seq and (line.seq > 1 or self.joined == len(line.keys))


@dataclass(frozen=True)
class Aside:
    """What a supplier paid others with one bill."""

    sent: int  # cents that they got already
    parts: dict  # {address: cents} that they still get
    locked: bool = True  # the contract keeps that money for them; if not, they wait until the company has it
    root: str = ""  # of the batch in which the supplier paid with it


@dataclass(frozen=True)
class BatchView:
    total: int  # cents
    count: int
    expires: int
    approvers: tuple  # only those who are still approvers; other approvals no longer count
    live: bool  # neither cancelled nor expired
    needs_two: bool  # fixed at the first approval
    cancelled: bool = False


@dataclass(frozen=True)
class Change:
    new: str
    by: str
    ready_at: int


@dataclass(frozen=True)
class Vouch:
    by: str  # who ordered from the supplier
    code: str  # the public half of the code in the link, as hex


@dataclass(frozen=True)
class ApproverChange:
    by: str
    ready_at: int | None  # None: a second approver must agree first
    second: str = ""


class Ledger:
    """What the server needs from the ledger. An operation is a JSON-able dict that travels through signing.

    draft -> payload (what the person signs) -> add_signature -> prepare -> send -> outcome
    People sign sha256(payload) with their own Stellar key. The server never sees that key.
    """

    label = ""
    practice = False
    explorer_site = ""  # where people can look at transactions
    address = ""  # of the company's contract
    network = ""  # where a browser can ask the contract itself, "" when there is no network

    progress = ""  # what the set-up of the account is doing, in one plain line

    def check(self) -> None:
        pass  # raises LedgerDown when the network does not answer

    def is_open(self) -> bool:
        raise NotImplementedError

    def open_account(self, people: dict[str, str], limit_cents: int) -> None:
        raise NotImplementedError

    def opening_cents(self) -> int:
        raise NotImplementedError

    def get_ready(self) -> None:
        pass  # the part of opening that needs no approver

    def explorer(self, tx: str) -> str:
        return ""

    # People sign: approve, repeat, cancel, pause, resume, vouch, cancel_change, approver_request, approver_cancel, and
    # approver_apply (signed by the new person). They sign with two keys: their own, and the one of their page.
    # `allow` says how much money may be set aside for the bills of a supplier; two approvers sign to raise it.
    # Suppliers sign: accept_token, link, request_change, offer, assign, assign_waiting. Whoever got a part of a bill signs: pass_on.
    def draft(self, action: str, signers: list[str], **args: Any) -> dict:
        raise NotImplementedError

    def payload(self, operation: dict, signer: str) -> bytes:
        raise NotImplementedError

    def unsigned_entry(self, operation: dict, signer: str) -> str:
        raise NotImplementedError  # for contract wallets (C...)

    def add_signature(self, operation: dict, signer: str, signature: bytes) -> dict:
        raise NotImplementedError

    def prepare(
        self, operation: dict, root: bytes = b"", lines: Sequence[PayLine] = (), batch: Sequence[PayLine] = ()
    ) -> Prepared:
        """`lines`: with the approval that completes a batch, these lines of it are paid in the same step."""
        raise NotImplementedError

    def draft_bill(
        self, action: str, signers: list[str], root: bytes, line: PayLine, batch: Sequence[PayLine], **what: Any
    ) -> dict:
        """About an approved bill. `offer`: the supplier takes `cents` for it now. `early`: an approver pays that.
        `assign`: the supplier pays `address` with `cents` of it. `assign_waiting`: the same, and it may wait for the money."""
        raise NotImplementedError

    # The server sends: nobody signs, the contract checks the approval
    def batch_root(self, lines: Sequence[PayLine]) -> bytes:
        raise NotImplementedError

    def follow(self, root: bytes, company: str, batch: str, lines: str) -> None:
        """When our batch `root` is paid, `company` pays its own approved `batch` in the same transaction."""
        raise LedgerRefused("this needs the test network: practice mode has one company only")

    def to_follow(self, root: bytes, lines: Sequence[PayLine], batch: Sequence[PayLine]) -> str:
        """The `lines` that `follow` of the company that pays us asks for: our approved bills, as our contract reads them."""
        raise LedgerRefused("this needs the test network: practice mode has one company only")

    def prepare_pay(self, root: bytes, lines: Sequence[PayLine], batch: Sequence[PayLine]) -> Prepared:
        raise NotImplementedError

    def prepare_lock(self, root: bytes, line: PayLine, batch: Sequence[PayLine]) -> Prepared:
        raise NotImplementedError  # sets the money aside for the parts of this bill that wait for it

    def prepare_pay_part(self, keys: Iterable[bytes], to: str) -> Prepared:
        raise NotImplementedError  # pays `to` its part of a bill, whatever happens to the rest of the bill

    def prepare_apply_change(self, payee: bytes) -> Prepared:
        raise NotImplementedError

    def prepare_remove_approver(self, remove: str) -> Prepared:
        raise NotImplementedError  # after the wait

    def send(self, prepared: Prepared) -> None:
        raise NotImplementedError

    def outcome(self, prepared: Prepared) -> str:
        """'done', 'failed', 'unknown', or 'dead' when it was never included and never can be."""
        raise NotImplementedError

    # Network fees, in stroops
    def charged(self, tx: str) -> int:
        return 0  # what a finished transaction cost

    def fee_money(self) -> int | None:
        return None  # what is left to pay fees with; None: there are no fees

    def refill(self) -> None:
        raise LedgerDown("Only the test network gives free lumens.")

    # Reading
    def paid(self, key: bytes) -> Paid:
        raise NotImplementedError

    def set_aside(self, key: bytes) -> Aside | None:
        raise NotImplementedError  # None: nobody was paid with this bill

    def all_aside(self) -> int:
        raise NotImplementedError  # cents set aside for all bills now

    def aside_of(self, payee: bytes) -> tuple:
        raise NotImplementedError  # the same for the bills of one supplier, and the most that is allowed for it

    def payee(self, payee: bytes) -> str | None:
        raise NotImplementedError

    def linked_by(self, payee: bytes) -> str | None:
        raise NotImplementedError  # who vouched for this supplier, and so cannot pay it alone

    def batch(self, root: bytes) -> BatchView | None:
        raise NotImplementedError

    def change(self, payee: bytes) -> Change | None:
        raise NotImplementedError

    def vouched(self, payee: bytes) -> Vouch | None:
        raise NotImplementedError

    def people(self) -> dict:
        raise NotImplementedError  # {address: page key}; for a colleague who does not approve both are the same

    def approvers(self) -> list:
        return [address for address, page in self.people().items() if address != page]

    def approver_change(self, remove: str, add: str, page: str) -> ApproverChange | None:
        raise NotImplementedError

    def left_for_one(self) -> int:
        raise NotImplementedError  # cents that one person may still approve alone now

    def paused(self) -> bool:
        raise NotImplementedError

    def balance(self) -> int:
        raise NotImplementedError  # all of the company's money, received money included

    def find_payment(self, payee: bytes, key: bytes, seq: int) -> str:
        raise NotImplementedError  # transaction, "" when no longer listed

    def deposits(self, cursor: str | None) -> tuple:
        raise NotImplementedError  # ([Received], new cursor)

    asset = ""  # "CODE:ISSUER", what customers pay with
    bank = None  # the service that pays this coin out to a bank: {"name", "coin", "issuer"}

    def ask_customer(self, payer: str, cents: int, address: str, bills: Sequence[tuple]) -> tuple[str, int]:
        raise NotImplementedError  # (what the customer's wallet signs, how many of `bills` it pays)

    def play_customer(self, cents: int, address: str, bills: Sequence[tuple] = ()) -> str:
        raise NotImplementedError  # demo and tests: someone pays with test money, and `bills` with it

    def needs_token(self, address: str) -> bool:
        """True when the address must first accept the token (a trustline) before it can be paid."""
        return False

    def holds(self, address: str) -> int:
        raise NotImplementedError  # cents in any wallet

    def for_each(self, ask: Callable, items: Iterable) -> dict:
        """{item: ask(item)}. The network answers several at the same time."""
        return {item: ask(item) for item in items}

    def paid_many(self, keys: Iterable[bytes]) -> dict:
        return self.for_each(self.paid, keys)

    def payee_many(self, payees: Iterable[bytes]) -> dict:
        return self.for_each(self.payee, payees)


def signed_digest(payload: bytes) -> bytes:
    return hashlib.sha256(payload).digest()
