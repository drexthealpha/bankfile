"""Practice ledger: a local file that follows the same payment rules as the contract. No network, no money.

Every page says so when it is in use."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from stellar_sdk import Keypair, StrKey
from stellar_sdk.exceptions import BadSignatureError

from ..references import unpack
from . import (
    ApproverChange,
    Aside,
    BatchView,
    Change,
    Ledger,
    LedgerDown,
    LedgerRefused,
    Paid,
    PayLine,
    Prepared,
    Received,
    Vouch,
    merkle,
    signed_digest,
)
from .errors import ERRORS

TABLES = """
CREATE TABLE IF NOT EXISTS setting(name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS payee(hash TEXT PRIMARY KEY, address TEXT, next TEXT, asked_by TEXT, ready INTEGER, linked_by TEXT);
CREATE TABLE IF NOT EXISTS vouch(payee TEXT PRIMARY KEY, by TEXT, code TEXT);
CREATE TABLE IF NOT EXISTS batch(root TEXT PRIMARY KEY, total INTEGER, count INTEGER, expires INTEGER,
  approvers TEXT, cancelled INTEGER DEFAULT 0, needs_two INTEGER, signed_over INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS alone(at REAL, total INTEGER);
CREATE TABLE IF NOT EXISTS approver_change(remove TEXT, "add" TEXT, page TEXT, asked_by TEXT, second TEXT, ready INTEGER,
  PRIMARY KEY(remove, "add", page));
CREATE TABLE IF NOT EXISTS removed(address TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS repeat(key TEXT, seq INTEGER, cents INTEGER, payee TEXT, approver TEXT, PRIMARY KEY(key, seq));
CREATE TABLE IF NOT EXISTS payment(key TEXT, seq INTEGER, cents INTEGER, payee TEXT, tx TEXT, joined INTEGER, first INTEGER,
  rest INTEGER, PRIMARY KEY(key, seq));
CREATE TABLE IF NOT EXISTS assigned(key TEXT PRIMARY KEY, root TEXT, joined INTEGER, first INTEGER, due INTEGER,
  least INTEGER, payee TEXT, sent TEXT DEFAULT '{}', parts TEXT DEFAULT '{}', locked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS offer(key TEXT PRIMARY KEY, root TEXT, cents INTEGER);
CREATE TABLE IF NOT EXISTS received(id INTEGER PRIMARY KEY, units INTEGER, tx TEXT, payer TEXT, memo TEXT);
CREATE TABLE IF NOT EXISTS tx(hash TEXT PRIMARY KEY, ok INTEGER);
"""
OPENING_CENTS = 1_000_000
MOST_PARTS = 20  # of one bill
MAX_PAUSE = 7 * 86_400  # that a pause holds back a part after its day
TOKEN = StrKey.encode_contract(bytes(32))  # stands for the token in the batch code
WHILE_PAUSED = "resume cancel cancel_change pause accept_token approver_request approver_cancel approver_apply".split()
WHILE_PAUSED += ["allow", "pass_on", "pay_part"]  # the last two look at the day themselves
WORDS = dict(ERRORS.values())

_raw = bytes.fromhex


def _json(value: dict | list[str]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _refuse(wrong: object, why: str) -> None:
    """`why`: the name of an error of the contract, or a sentence where practice needs none of its names."""
    if wrong:
        raise LedgerRefused(WORDS.get(why, why), why if why in WORDS else "")


class PracticeLedger(Ledger):
    label = "PRACTICE (no ledger, no money)"
    practice = True
    address = TOKEN  # one address stands for the contract and for its token

    def __init__(
        self, path: Path, change_wait: int = 60, window: int = 86_400, coin: str = "EUR", opening: int = OPENING_CENTS
    ) -> None:
        issuer = StrKey.encode_ed25519_public_key(hashlib.sha256(b"practice " + coin.encode()).digest())
        self.asset, self.opening = f"{coin}:{issuer}", opening
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.executescript(TABLES)
        self.lock = threading.RLock()
        self.change_wait, self.window = change_wait, window
        self.down = False  # tests set this to act out a lost network
        self.off_switch = Path(path).with_suffix(".off")  # for tests in another process

    def _check_network(self) -> None:
        if self.down or self.off_switch.exists():
            raise LedgerDown("The practice ledger is switched off.")

    def _one(self, sql: str, *args: Any) -> tuple | None:
        self._check_network()
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    def _setting(self, name: str, default: dict | int | None = None) -> Any:
        row = self._one("SELECT value FROM setting WHERE name=?", name)
        return json.loads(row[0]) if row else default

    def _set(self, name: str, value: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO setting VALUES(?,?)", (name, json.dumps(value)))

    # account
    def is_open(self) -> bool:
        return self._setting("people") is not None

    def open_account(self, people: dict[str, str], limit_cents: int) -> None:
        _refuse(self.is_open(), "The account is already open.")
        self._set("people", people)
        self._set("limit", limit_cents)
        self.deposit(self.opening)

    def opening_cents(self) -> int:
        return self.opening

    def deposit(self, cents: int, payer: str = "", memo: str = "", parts: int = 0, tx: str = "") -> str:
        """`parts` are units below a cent, which a stranger can send."""
        n = self._one("SELECT COUNT(*) FROM received")[0]
        tx = tx or hashlib.sha256(b"d%d" % n).hexdigest()
        self.db.execute(
            "INSERT INTO received(units, tx, payer, memo) VALUES(?,?,?,?)",
            (cents * merkle.UNITS_PER_CENT + parts, tx, payer, memo),
        )
        return tx

    def play_customer(self, cents: int, address: str, bills: Sequence[tuple] = ()) -> str:
        """The invoice and `bills` in one step, or the invoice alone when a bill is refused, as `ask_customer` does."""
        memo = unpack(int.from_bytes(StrKey.decode_muxed_contract(address)[32:]))
        paid: dict[str, Any] = {"cents": cents, "payer": Keypair.random().public_key, "memo": memo}
        rows = [{"root": root.hex(), "lines": self._rows(a), "batch": self._rows(b)} for root, a, b in bills]
        try:
            prepared = self._unsigned("collect", paid | {"bills": rows})
        except LedgerRefused:
            return self.deposit(**paid)
        self.send(prepared)
        return prepared.tx

    def _do_collect(self, op: dict, tx: str, cents: int, payer: str, memo: str, bills: list[dict]) -> None:
        self.deposit(cents, payer, memo, tx=tx)
        for bill in bills:
            self._do_pay(op, tx, **bill)

    # signing
    def batch_root(self, lines: Sequence[PayLine]) -> bytes:
        return merkle.root([merkle.line_leaf(line, TOKEN) for line in lines])

    @staticmethod
    def _rows(lines: Sequence[PayLine]) -> list[list]:
        return [[[k.hex() for k in p.keys], p.seq, p.payee.hex(), p.cents, p.address, p.due] for p in lines]

    def draft(self, action: str, signers: list[str], **args: Any) -> dict:
        args = {k: v.hex() if isinstance(v, bytes) else v for k, v in args.items()}
        operation = {"action": action, "args": args, "signers": list(signers), "signed": {}, "nonce": time.time_ns()}
        self._apply(self._prepared(operation), dry=True)  # as the simulation does: refused before anyone signs
        return operation

    def payload(self, operation: dict, signer: str) -> bytes:
        return _json(
            {
                "practice": True,
                "action": operation["action"],
                "args": operation["args"],
                "signer": signer,
                "nonce": operation["nonce"],
            }
        ).encode()

    def unsigned_entry(self, operation: dict, signer: str) -> str:
        return ""

    def add_signature(self, operation: dict, signer: str, signature: bytes) -> dict:
        _refuse(signer not in operation["signers"], "This signature was not asked from that address.")
        _refuse(signer.startswith("C"), "The practice ledger cannot check contract wallets.")
        try:
            Keypair.from_public_key(signer).verify(signed_digest(self.payload(operation, signer)), signature)
        except BadSignatureError:
            raise LedgerRefused("The signature does not match the address.") from None
        return operation | {"signed": operation["signed"] | {signer: base64.b64encode(signature).decode()}}

    def prepare(
        self, operation: dict, root: bytes = b"", lines: Sequence[PayLine] = (), batch: Sequence[PayLine] = ()
    ) -> Prepared:
        missing = [s for s in operation["signers"] if s not in operation["signed"]]
        _refuse(missing, "A signature is still missing.")
        if not lines:
            return self._prepared(operation)
        prepared = self._prepared(operation | {"pay": {"lines": self._rows(lines), "batch": self._rows(batch)}})
        self._apply(prepared, dry=True)
        return prepared

    def prepare_pay(self, root: bytes, lines: Sequence[PayLine], batch: Sequence[PayLine]) -> Prepared:
        args = {"root": root.hex(), "lines": self._rows(lines), "batch": self._rows(batch)}
        return self._unsigned("pay", args)

    def _unsigned(self, action: str, args: dict) -> Prepared:
        prepared = self._prepared({"action": action, "args": args, "nonce": time.time_ns()})
        self._apply(prepared, dry=True)  # as a simulation: a refusal is known before anything is sent
        return prepared

    def prepare_lock(self, root: bytes, line: PayLine, batch: Sequence[PayLine]) -> Prepared:
        return self._unsigned("lock", {"root": root.hex(), "lines": self._rows([line]), "batch": self._rows(batch)})

    def try_pay(
        self, root: bytes, line: PayLine, batch: Sequence[PayLine], sent: dict, changed_cents: Any = None
    ) -> Any:
        return self._refusal(self.prepare_pay, root, [replace(line, cents=changed_cents or line.cents)], batch)

    def draft_bill(
        self, action: str, signers: list[str], root: bytes, line: PayLine, batch: Sequence[PayLine], **what: Any
    ) -> dict:
        if not action.startswith("assign"):
            what["key"] = line.keys[0]
        return self.draft(action, signers, root=root, lines=self._rows([line]), batch=self._rows(batch), **what)

    def try_pass_on(self, root: bytes, line: PayLine, batch: Sequence[PayLine]) -> Any:
        to = {"address": Keypair.random().public_key, "cents": line.cents}
        return self._refusal(self.draft_bill, "assign", [line.address], root, line, batch, **to)

    def _refusal(self, call: Callable, *args: Any, **kwargs: Any) -> Any:
        try:
            call(*args, **kwargs)
        except LedgerRefused as refusal:
            return refusal, ""
        raise LedgerDown("The practice ledger would accept this call.")

    def try_let_in(self, payee: bytes) -> Any:
        own = Keypair.random().public_key
        return self._refusal(self.draft, "link", [own], payee=payee, address=own, code=bytes(64))

    def prepare_pay_part(self, keys: Iterable[bytes], to: str) -> Prepared:
        return self._unsigned("pay_part", {"keys": [k.hex() for k in keys], "address": to})

    def prepare_apply_change(self, payee: bytes) -> Prepared:
        return self._unsigned("apply_change", {"payee": payee.hex()})

    def _prepared(self, operation: dict) -> Prepared:
        body = _json(operation)
        return Prepared(hashlib.sha256(body.encode()).hexdigest(), body, int(time.time()) + 60)

    # sending
    def send(self, prepared: Prepared) -> None:
        if self._one("SELECT 1 FROM tx WHERE hash=?", prepared.tx):
            return
        self._apply(prepared)

    def _apply(self, prepared: Prepared, dry: bool = False) -> None:
        operation = json.loads(prepared.body)
        with self.lock:
            self._one("SELECT 1")
            _refuse(self._setting("paused") and operation["action"] not in WHILE_PAUSED, "Paused")
            self.db.execute("BEGIN IMMEDIATE")
            try:
                getattr(self, "_do_" + operation["action"])(operation, prepared.tx, **operation["args"])
                if "pay" in operation:
                    self._do_pay(operation, prepared.tx, operation["args"]["root"], **operation["pay"])
                self.db.execute("INSERT INTO tx VALUES(?,1)", (prepared.tx,))
                self.db.execute("ROLLBACK" if dry else "COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def outcome(self, prepared: Prepared) -> str:
        if self._one("SELECT 1 FROM tx WHERE hash=?", prepared.tx):
            return "done"
        return "dead" if time.time() > prepared.valid_until else "unknown"

    def _approver(self, operation: dict) -> str:
        signer = operation["signers"][-1]
        _refuse(
            signer not in self.approvers() or operation["signers"][0] != self.people()[signer],
            "NotApprover",
        )
        return signer

    def _do_approve(self, op: dict, tx: str, root: str, total: int, count: int, expires: int) -> None:
        who = self._approver(op)
        _refuse(expires <= time.time(), "BatchExpired")
        row = self._one("SELECT total, count, expires, approvers, cancelled, signed_over FROM batch WHERE root=?", root)
        passed_on = row and row[5] and not row[4]
        _refuse(passed_on and row[:2] != (total, count), "BatchMismatch")
        names = [a for a in json.loads(row[3]) if a in self.approvers()] if row else []
        if row and (row[4] or row[2] <= time.time() or not names):
            row, names = None, []  # cancelled, expired, or approved only by people who left: starts from zero
        _refuse(row and row[:3] != (total, count, expires), "BatchMismatch")
        _refuse(len(names) > 1, "AlreadyApproved")
        _refuse(who in names, "SamePerson")
        if row:
            self.db.execute("UPDATE batch SET approvers=? WHERE root=?", (_json(names + [who]), root))
            return
        needs_two = total > self.left_for_one()
        if not needs_two:
            self.db.execute("INSERT INTO alone VALUES(?,?)", (time.time(), total))
        # What suppliers offered, or paid with money that was not there yet, ended with the approval before this one.
        self.db.execute("DELETE FROM assigned WHERE root=? AND NOT locked", (root,))
        self.db.execute("DELETE FROM offer WHERE root=?", (root,))
        self.db.execute(
            "INSERT OR REPLACE INTO batch VALUES(?,?,?,?,?,0,?,?)",
            (root, total, count, expires, _json([who]), needs_two, passed_on or 0),
        )

    def _do_repeat(self, op: dict, tx: str, key: str, seq: int, cents: int, payee: str) -> None:
        who, paid = self._approver(op), self.paid(_raw(key))
        _refuse(not paid.count or seq != paid.last_seq + 1, "BadSequence")
        self.db.execute("INSERT OR REPLACE INTO repeat VALUES(?,?,?,?,?)", (key, seq, cents, payee, who))

    def _do_cancel(self, op: dict, tx: str, root: str) -> None:
        self._approver(op)
        _refuse(
            not self.db.execute("UPDATE batch SET cancelled=1 WHERE root=? AND NOT cancelled", (root,)).rowcount,
            "BatchNotFound",
        )

    def _do_pause(self, op: dict, tx: str) -> None:
        self._approver(op)
        self._set("resume_vote", None)
        self._set("paused", True)

    def _do_resume(self, op: dict, tx: str) -> None:
        who, first = self._approver(op), self._setting("resume_vote")
        _refuse(not self._setting("paused"), "NotPaused")
        first = first if first == who or first in self.approvers() else None
        _refuse(first == who, "Another approver must agree to start again.")
        self._set("resume_vote", None if first else who)
        self._set("paused", not first)

    def _after(self, remove: str, add: str, page: str) -> dict[str, str]:
        """The people after a change, if it is allowed. Someone who was removed can never come back."""
        people = self.people()
        _refuse(remove and remove not in people, "NotApprover")
        known = people.get(add) == page or (add != remove and add in people)
        _refuse(
            not (remove or add) or known or self._one("SELECT 1 FROM removed WHERE address=?", add),
            "BadAddress",
        )
        people.pop(remove, None)
        if add:
            people[add] = page
        _refuse(
            sum(address != page for address, page in people.items()) < 2,
            "TooFewApprovers",
        )
        return people

    def _do_approver_request(self, op: dict, tx: str, remove: str, add: str, page: str) -> None:
        who = self._approver(op)
        self._after(remove, add, page)
        waiting = self.approver_change(remove, add, page)
        _refuse(waiting and waiting.ready_at, "ChangePending")
        _refuse(waiting and waiting.by == who, "SamePerson")
        if waiting and waiting.by in self.approvers():
            both, ready = (waiting.by, who), int(time.time()) + self.change_wait
        else:
            both, ready = (who, ""), None
        self.db.execute("INSERT OR REPLACE INTO approver_change VALUES(?,?,?,?,?,?)", (remove, add, page, *both, ready))

    def _forget_change(self, *change: Any) -> None:
        self.db.execute('DELETE FROM approver_change WHERE remove=? AND "add"=? AND page=?', change)

    def _do_approver_cancel(self, op: dict, tx: str, remove: str, add: str, page: str) -> None:
        _refuse(self._approver(op) == remove, "SamePerson")
        _refuse(not self.approver_change(remove, add, page), "NoChange")
        self._forget_change(remove, add, page)

    def _do_approver_apply(self, op: dict, tx: str, remove: str, add: str, page: str) -> None:
        change = self.approver_change(remove, add, page)
        _refuse(
            not change or not change.ready_at or change.ready_at > time.time(),
            "TooEarly",
        )
        _refuse(not {change.by, change.second} <= {*self.approvers()}, "NotApprover")
        _refuse(add and set(op["signers"]) != {add, page}, "The new person did not sign.")
        self._set("people", self._after(remove, add, page))
        if remove and remove != add:
            self.db.execute("INSERT INTO removed VALUES(?)", (remove,))
        self._forget_change(remove, add, page)

    def prepare_remove_approver(self, remove: str) -> Prepared:
        return self._unsigned("approver_apply", {"remove": remove, "add": "", "page": ""})

    def _do_vouch(self, op: dict, tx: str, payee: str, code: str) -> None:
        by = op["signers"][-1]
        _refuse(self.people().get(by) != op["signers"][0], "NotApprover")
        self.db.execute("INSERT OR REPLACE INTO vouch VALUES(?,?,?)", (payee, by, code))

    def _do_link(self, op: dict, tx: str, payee: str, address: str, code: str) -> None:
        """`code`: what the holder of the private link signed with the code in it."""
        vouch = self.vouched(_raw(payee))
        _refuse(not vouch, "NotVouched")
        _refuse(vouch.by not in self.people(), "NotApprover")
        try:
            key = Keypair.from_raw_ed25519_public_key(_raw(vouch.code))
            key.verify(merkle.code_message(TOKEN, _raw(payee), address), _raw(code))
        except BadSignatureError:
            raise LedgerRefused("This does not come from the link that the company sent.") from None
        _refuse(vouch.by == address, "SamePerson")
        _refuse(op["signers"] != [address], "The supplier did not sign.")
        self.db.execute("DELETE FROM vouch WHERE payee=?", (payee,))
        if self.payee(_raw(payee)):
            return self._start_change(payee, address, vouch.by)
        self.db.execute("INSERT INTO payee(hash, address, linked_by) VALUES(?,?,?)", (payee, address, vouch.by))

    def _do_accept_token(self, op: dict | None, tx: str, address: str) -> None:
        self._set("token:" + address, True)

    def needs_token(self, address: str) -> bool:
        return not self._setting("token:" + address)

    def _start_change(self, payee: str, new: str, by: str) -> None:
        address, waiting = self._one("SELECT address, next FROM payee WHERE hash=?", payee)
        _refuse(new == address, "BadAddress")
        _refuse(waiting, "ChangePending")
        ready = int(time.time()) + self.change_wait
        self.db.execute("UPDATE payee SET next=?, asked_by=?, ready=? WHERE hash=?", (new, by, ready, payee))

    def _do_request_change(self, op: dict, tx: str, payee: str, new: str) -> None:
        _refuse(op["signers"] != [self.payee(_raw(payee))], "Only the supplier's present address can ask for this.")
        self._start_change(payee, new, op["signers"][0])

    def _do_apply_change(self, op: dict, tx: str, payee: str) -> None:
        change = self.change(_raw(payee))
        _refuse(not change or change.ready_at > time.time(), "TooEarly")
        old = self.payee(_raw(payee))
        _refuse(
            change.by != old and change.by not in self.people(),
            "NotApprover",
        )
        # After the supplier's own change, who vouched for the supplier at first still counts.
        self.db.execute(
            "UPDATE payee SET linked_by=CASE WHEN asked_by=address THEN linked_by ELSE asked_by END, address=next,"
            " next=NULL, asked_by=NULL, ready=NULL WHERE hash=?",
            (payee,),
        )

    def _do_cancel_change(self, op: dict, tx: str, payee: str) -> None:
        if op["signers"][0] != self.payee(_raw(payee)):
            self._approver(op)
        _refuse(not self.change(_raw(payee)), "NoChange")
        self.db.execute("UPDATE payee SET next=NULL, asked_by=NULL, ready=NULL WHERE hash=?", (payee,))

    def _approved(self, root: str, lines: list[list], batch: list[list]) -> list:
        """Who approved exactly these lines."""
        row = self._one("SELECT total, count, expires, approvers, cancelled, needs_two FROM batch WHERE root=?", root)
        _refuse(not row, "BatchNotFound")
        _refuse(row[4], "BatchCancelled")
        approvers = [a for a in json.loads(row[3]) if a in self.approvers()]
        changed = [line for line in lines if not self._agreed(root, *line[:2])]
        _refuse(changed and row[2] <= time.time(), "BatchExpired")
        _refuse(changed and len(approvers) < (2 if row[5] else 1), "SecondApprovalNeeded")
        frozen = [
            PayLine(tuple(_raw(k) for k in keys), seq, _raw(payee), cents, address, due)
            for keys, seq, payee, cents, address, due in batch
        ]
        _refuse(
            self.batch_root(frozen).hex() != root or any(line not in batch for line in lines),
            "LineNotInBatch",
        )
        for _, _, payee, _, address, _ in changed:
            _refuse(
                self.payee(_raw(payee)) != address,
                "The supplier's address changed after approval. Approve it again.",
            )
            _refuse(
                approvers == [self.linked_by(_raw(payee))],
                "OnlyLinkerApproved",
            )
        return approvers

    def _agreed(self, root: str, keys: list[str], seq: int) -> bool | tuple[int] | None:
        """Money is locked for parts of the line in this batch, so what was approved then stays good for it."""
        locked = "SELECT 1 FROM assigned a JOIN batch b USING(root) WHERE key=? AND root=? AND locked AND signed_over"
        return seq == 1 and self._one(locked, keys[0], root)

    def _parts(self, seq: int, keys: list[str], root: str | None = None) -> tuple | None:
        """What the supplier paid with this bill already: (root, due, {address: cents paid}, {address: cents unpaid},
        locked). Parts that wait for their money count in their own batch only, when `root` says which one it is."""
        sql = (
            "SELECT root, joined, due, sent, parts, locked FROM assigned WHERE key=? AND ?=1"
            " AND (locked OR root=COALESCE(?, root))"
        )
        first, *others = [self._one(sql, key, seq, root) for key in keys]
        _refuse(any(o != first for o in others) or first and first[1] != len(keys), "AssignedApart")
        return first and (first[0], first[2], json.loads(first[3]), json.loads(first[4]), first[5])

    @staticmethod
    def _used(parts: tuple | None) -> int:
        return sum([*parts[2].values(), *parts[3].values()]) if parts else 0

    def _save_parts(self, keys: list[str], sent: dict, parts: dict) -> None:
        for key in keys:
            self.db.execute("UPDATE assigned SET sent=?, parts=? WHERE key=?", (_json(sent), _json(parts), key))

    @staticmethod
    def _give(parts: dict, address: str, cents: int, least: int) -> None:
        """No part is so small that others could not get one: then one who has a part could cut it into 20."""
        parts[address] = parts.get(address, 0) + cents
        _refuse(parts[address] < least, "PartTooSmall")

    def _least(self, keys: list[str]) -> int:
        return self._one("SELECT least FROM assigned WHERE key=?", keys[0])[0]

    def _cover(self, cents: int) -> None:
        """Money that is set aside for parts pays nothing else."""
        _refuse(self.balance() < self.all_aside() + cents, "NotCovered")

    def _unpaid_bill(self, root: str, lines: list[list], batch: list[list]) -> tuple:
        """An approved line that can still be signed over or offered for less: (keys, payee, cents, address)."""
        self._approved(root, lines, batch)
        ((keys, seq, payee, cents, supplier, _),) = lines
        _refuse(self._parts(seq, keys, root) or seq != 1 or self.paid(_raw(keys[0])).count, "NothingToAssign")
        return keys, payee, cents, supplier

    def _do_offer(
        self, op: dict, tx: str, key: str, cents: int, root: str, lines: list[list], batch: list[list]
    ) -> None:
        _, _, most, supplier = self._unpaid_bill(root, lines, batch)
        _refuse(not 0 < cents <= most, "BadAmount")
        _refuse(op["signers"] != [supplier], "The supplier did not sign.")
        self.db.execute("INSERT OR REPLACE INTO offer VALUES(?,?,?)", (key, root, cents))

    def _do_early(
        self, op: dict, tx: str, key: str, cents: int, root: str, lines: list[list], batch: list[list]
    ) -> None:
        self._approver(op)
        offer = self._one("SELECT root, cents FROM offer WHERE key=?", key)
        _refuse(offer != (root, cents), "NoOffer")  # an offer counts for the approval that it was made for
        keys, payee, _, _ = self._unpaid_bill(root, lines, batch)
        self.db.execute("DELETE FROM offer WHERE key=?", (key,))
        self._record(tx, keys, 1, cents, payee, root)

    def _record(self, tx: str, keys: list[str], seq: int, cents: int, payee: str, root: str) -> None:
        rest = cents - self._used(parts := self._parts(seq, keys, root))
        _refuse(rest < 0, "BadAmount")
        self._cover(rest if parts and parts[4] else cents)
        self.db.executemany(
            "INSERT INTO payment VALUES(?,?,?,?,?,?,?,?)",
            [(k, seq, cents, payee, tx, len(keys), k == keys[0], rest) for k in keys],
        )
        if parts:
            _, _, sent, unpaid, _ = parts
            self.db.executemany("UPDATE assigned SET locked=1 WHERE key=?", [(key,) for key in keys])
            self._save_parts(keys, {who: sent.get(who, 0) + unpaid.get(who, 0) for who in {**sent, **unpaid}}, {})

    def _do_allow(self, op: dict, tx: str, payee: str, cents: int) -> None:
        most, asked = "aside:" + payee, "aside_vote:" + payee
        who, vote = self._approver(op), self._setting(asked)
        _refuse(cents < 0, "BadAmount")
        first = vote[1] if vote and vote[0] == cents else None
        lower = cents <= self._setting(most, 0)
        _refuse(not lower and first == who, "SamePerson")
        if not lower and first not in self.approvers():
            return self._set(asked, [cents, who])
        self._set(asked, None)
        self._set(most, cents)

    def _do_assign_waiting(self, op: dict, tx: str, **what: Any) -> None:
        self._do_assign(op, tx, waits=True, **what)

    def _do_assign(
        self,
        op: dict,
        tx: str,
        root: str,
        lines: list[list],
        batch: list[list],
        address: str,
        cents: int,
        waits: bool = False,
    ) -> None:
        _refuse(address == TOKEN, "BadAddress")
        self._approved(root, lines, batch)
        ((keys, seq, payee, most, supplier, due),) = lines
        if parts := self._parts(seq, keys, root):  # what is left is the supplier's, wherever it is paid now
            paid = any(self.paid(_raw(key)).count for key in keys)
            _refuse(paid or parts[0] != root or most == self._used(parts), "NothingToAssign")
            supplier, most = self.payee(_raw(payee)), most - self._used(parts)
        else:
            self._unpaid_bill(root, lines, batch)
        _refuse(op["signers"] != [supplier], "The supplier did not sign.")
        _refuse(not 0 < cents <= most, "BadAmount")
        _refuse(self.needs_token(address), "That wallet does not accept this token yet.")
        for key in keys:  # what waited in a batch that ended does not count any more
            self.db.execute("DELETE FROM assigned WHERE key=? AND NOT locked AND root<>?", (key, root))
        rows = [(key, root, len(keys), key == keys[0], due, -(-lines[0][3] // MOST_PARTS), payee) for key in keys]
        fields = "INSERT OR IGNORE INTO assigned(key, root, joined, first, due, least, payee) VALUES(?,?,?,?,?,?,?)"
        self.db.executemany(fields, rows)
        _, _, sent, unpaid, locked = self._parts(seq, keys, root)
        self._give(unpaid, address, cents, self._least(keys))
        try:
            self._lock(root, payee, keys, cents if locked else sum(unpaid.values()))
        except LedgerRefused as refusal:
            if locked or not waits or refusal.name != "NotCovered":
                raise
        self._save_parts(keys, sent, unpaid)

    def _lock(self, root: str, payee: str, keys: list[str], cents: int) -> None:
        """Sets the money aside for the parts of a bill, if the company holds and allows so much."""
        now, allowed = self.aside_of(_raw(payee))
        _refuse(now + cents > allowed, "OverAsideLimit")
        self._cover(cents)
        self.db.executemany("UPDATE assigned SET locked=1 WHERE key=?", [(key,) for key in keys])
        self.db.execute("UPDATE batch SET signed_over=1 WHERE root=?", (root,))

    def _do_lock(self, op: dict, tx: str, root: str, lines: list[list], batch: list[list]) -> None:
        self._approved(root, lines, batch)
        ((keys, seq, payee, *_),) = lines
        parts = self._parts(seq, keys, root)
        paid = any(self.paid(_raw(key)).count for key in keys)
        _refuse(paid or not parts or parts[4], "NothingToAssign")
        self._lock(root, payee, keys, self._used(parts))

    def _unpaid_part(self, keys: list[str], address: str) -> tuple:
        """(cents, due, paid parts, the other unpaid parts, locked) of a part that may move now."""
        parts = self._parts(1, keys)
        _refuse(not parts or address not in parts[3], "NothingToAssign")
        root, due, sent, unpaid, locked = parts
        _refuse(self.paused() and time.time() < due + MAX_PAUSE, "Paused")
        if not locked:
            expires, cancelled = self._one("SELECT expires, cancelled FROM batch WHERE root=?", root)
            over = cancelled or expires <= time.time() or any(self.paid(_raw(key)).count for key in keys)
            _refuse(over, "NothingToAssign")
        return unpaid.pop(address), due, sent, unpaid, locked

    def _do_pass_on(self, op: dict, tx: str, keys: list[str], address: str, cents: int) -> None:
        _refuse(address == TOKEN, "BadAddress")
        _refuse(self.needs_token(address), "That wallet does not accept this token yet.")
        (owner,) = op["signers"]
        has, _, sent, unpaid, _ = self._unpaid_part(keys, owner)
        _refuse(not 0 < cents <= has, "BadAmount")
        _refuse(owner == address, "BadAddress")
        if cents < has:
            self._give(unpaid, owner, has - cents, self._least(keys))
        self._give(unpaid, address, cents, self._least(keys))
        self._save_parts(keys, sent, unpaid)

    def _do_pay_part(self, op: dict, tx: str, keys: list[str], address: str) -> None:
        cents, due, sent, unpaid, locked = self._unpaid_part(keys, address)
        _refuse(not locked, "NotCovered")
        _refuse(due > time.time(), "TooEarly")
        self._save_parts(keys, sent | {address: sent.get(address, 0) + cents}, unpaid)

    def _do_pay(self, op: dict, tx: str, root: str, lines: list[list], batch: list[list]) -> None:
        approvers = self._approved(root, lines, batch)
        for keys, seq, payee, cents, address, due in lines:
            _refuse(due > time.time(), "TooEarly")
            _refuse(self.needs_token(address), "The supplier's wallet does not accept this token yet.")
            _refuse(seq > 1 and len(keys) > 1, "BadSequence")
            _refuse(
                any(seq != self.paid(_raw(k)).last_seq + 1 for k in keys),
                "AlreadyPaid",
            )
            allowed = "SELECT approver FROM repeat WHERE key=? AND seq=? AND cents=? AND payee=?"
            _refuse(
                seq > 1
                and not {*(self._one(allowed, keys[0], seq, cents, payee) or ())}
                & {*self.approvers()} - {approvers[0]},
                "RepeatNotApproved",
            )
            self._record(tx, keys, seq, cents, payee, root)

    # reading
    def paid(self, key: bytes) -> Paid:
        return Paid(
            *self._one(
                "SELECT COALESCE(SUM(cents),0), COUNT(*), COALESCE(MAX(seq),0),"
                " COALESCE(MAX(CASE WHEN seq=1 THEN joined END),0) FROM payment WHERE key=?",
                key.hex(),
            )
        )

    def set_aside(self, key: bytes) -> Aside | None:
        row = self._one("SELECT sent, parts, locked, root FROM assigned WHERE key=?", key.hex())
        return Aside(sum(json.loads(row[0]).values()), json.loads(row[1]), bool(row[2]), row[3]) if row else None

    def _all_parts(self, column: str, payee: str | None = None) -> list:
        """The paid ("sent") or unpaid ("parts") ones that money is locked for: [(address, cents)]."""
        sql = f"SELECT {column} FROM assigned WHERE first=1 AND locked AND payee=COALESCE(?, payee)"
        rows = self.db.execute(sql, (payee,)).fetchall()
        return [part for (row,) in rows for part in json.loads(row).items()]

    def all_aside(self) -> int:
        return sum(cents for _, cents in self._all_parts("parts"))

    def aside_of(self, payee: bytes) -> tuple:
        parts = self._all_parts("parts", payee.hex())
        return sum(cents for _, cents in parts), self._setting("aside:" + payee.hex(), 0)

    def payee(self, payee: bytes) -> str | None:
        row = self._one("SELECT address FROM payee WHERE hash=?", payee.hex())
        return row[0] if row else None

    def linked_by(self, payee: bytes) -> str | None:
        row = self._one("SELECT linked_by FROM payee WHERE hash=?", payee.hex())
        return row[0] if row else None

    def batch(self, root: bytes) -> BatchView | None:
        row = self._one(
            "SELECT total, count, expires, approvers, cancelled, needs_two FROM batch WHERE root=?", root.hex()
        )
        if not row:
            return None
        total, count, expires, approvers, cancelled, needs_two = row
        live = not cancelled and expires > time.time()
        still = tuple(a for a in json.loads(approvers) if a in self.approvers())
        return BatchView(total, count, expires, still, live, bool(needs_two), bool(cancelled))

    def people(self) -> dict:
        return self._setting("people", {})

    def vouched(self, payee: bytes) -> Vouch | None:
        row = self._one("SELECT by, code FROM vouch WHERE payee=?", payee.hex())
        return Vouch(*row) if row else None

    def approver_change(self, *change: Any) -> ApproverChange | None:
        sql = 'SELECT asked_by, ready, second FROM approver_change WHERE remove=? AND "add"=? AND page=?'
        row = self._one(sql, *change)
        return ApproverChange(*row) if row else None

    def left_for_one(self) -> int:
        return (
            self._setting("limit")
            - self._one("SELECT COALESCE(SUM(total),0) FROM alone WHERE at>?", time.time() - self.window)[0]
        )

    def change(self, payee: bytes) -> Change | None:
        row = self._one("SELECT next, asked_by, ready FROM payee WHERE hash=? AND next IS NOT NULL", payee.hex())
        return Change(*row) if row else None

    def paused(self) -> bool:
        return bool(self._setting("paused"))

    def find_payment(self, payee: bytes, key: bytes, seq: int) -> str:
        row = self._one("SELECT tx FROM payment WHERE key=? AND seq=?", key.hex(), seq)
        return row[0] if row else ""

    def balance(self) -> int:
        """A line with several keys is one payment; its first key (first = 1) stands for the money."""
        return (
            self._one("SELECT COALESCE(SUM(units),0) FROM received")[0] // merkle.UNITS_PER_CENT
            - self._one("SELECT COALESCE(SUM(rest),0) FROM payment WHERE first=1")[0]
            - sum(cents for _, cents in self._all_parts("sent"))
        )

    def holds(self, address: str) -> int:
        """What a wallet got. Nobody spends in practice."""
        sql = "SELECT COALESCE(SUM(p.rest),0) FROM payment p JOIN payee s ON s.hash=p.payee WHERE p.first=1 AND s.address=?"
        return self._one(sql, address)[0] + sum(cents for to, cents in self._all_parts("sent") if to == address)

    def deposits(self, cursor: str | None) -> tuple:
        self._check_network()
        rows = self.db.execute(
            "SELECT id, units, tx, payer, memo FROM received WHERE id>? ORDER BY id", (int(cursor or 1),)
        ).fetchall()  # 1 is the opening balance
        return [Received(f"deposit-{i}", *rest) for i, *rest in rows], str(rows[-1][0]) if rows else cursor
