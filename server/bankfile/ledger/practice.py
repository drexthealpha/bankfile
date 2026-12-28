"""Practice ledger: a local file that follows the same payment rules as the contract. No network, no money.

It exists for tests and for trying the screens. Every page says so when it is in use."""

import base64
import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import replace
from pathlib import Path

from stellar_sdk import Keypair, StrKey
from stellar_sdk.exceptions import BadSignatureError

from . import (
    ApproverChange,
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

TABLES = """
CREATE TABLE IF NOT EXISTS setting(name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS payee(hash TEXT PRIMARY KEY, address TEXT, next TEXT, asked_by TEXT, ready INTEGER, linked_by TEXT);
CREATE TABLE IF NOT EXISTS vouch(payee TEXT PRIMARY KEY, by TEXT, code TEXT);
CREATE TABLE IF NOT EXISTS batch(root TEXT PRIMARY KEY, total INTEGER, count INTEGER, expires INTEGER,
  approvers TEXT, cancelled INTEGER DEFAULT 0, needs_two INTEGER);
CREATE TABLE IF NOT EXISTS alone(at REAL, total INTEGER);
CREATE TABLE IF NOT EXISTS approver_change(remove TEXT, "add" TEXT, page TEXT, asked_by TEXT, second TEXT, ready INTEGER,
  PRIMARY KEY(remove, "add", page));
CREATE TABLE IF NOT EXISTS removed(address TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS repeat(key TEXT, seq INTEGER, cents INTEGER, payee TEXT, approver TEXT, PRIMARY KEY(key, seq));
CREATE TABLE IF NOT EXISTS payment(key TEXT, seq INTEGER, cents INTEGER, payee TEXT, tx TEXT, joined INTEGER, first INTEGER,
  PRIMARY KEY(key, seq));
CREATE TABLE IF NOT EXISTS received(id INTEGER PRIMARY KEY, units INTEGER, tx TEXT, payer TEXT, memo TEXT);
CREATE TABLE IF NOT EXISTS tx(hash TEXT PRIMARY KEY, ok INTEGER);
"""
OPENING_CENTS = 1_000_000
TOKEN = StrKey.encode_contract(bytes(32))  # stands for the token in the batch code
WHILE_PAUSED = (
    "resume",
    "cancel",
    "cancel_change",
    "pause",
    "accept_token",
    "approver_request",
    "approver_cancel",
    "approver_apply",
)


_raw = bytes.fromhex


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _refuse(wrong, why, code=""):
    if wrong:
        raise LedgerRefused(why, code)


class PracticeLedger(Ledger):
    label = "PRACTICE (no ledger, no money)"
    practice = True
    address = TOKEN  # one address stands for the contract and for its token

    def __init__(self, path, change_wait=60, window=86_400):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.executescript(TABLES)
        self.lock = threading.RLock()
        self.change_wait, self.window = change_wait, window
        self.down = False  # tests set this to act out a lost network
        self.off_switch = Path(path).with_suffix(".off")  # the attack tests, in another process, make this file instead

    def _check_network(self):
        if self.down or self.off_switch.exists():
            raise LedgerDown("The practice ledger is switched off.")

    def _one(self, sql, *args):
        self._check_network()
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    def _setting(self, name, default=None):
        row = self._one("SELECT value FROM setting WHERE name=?", name)
        return json.loads(row[0]) if row else default

    def _set(self, name, value):
        self.db.execute("INSERT OR REPLACE INTO setting VALUES(?,?)", (name, json.dumps(value)))

    # account
    def is_open(self):
        return self._setting("people") is not None

    def open_account(self, people, limit_cents):
        _refuse(self.is_open(), "The account is already open.")
        self._set("people", people)
        self._set("limit", limit_cents)
        self.open_receiver()
        self.deposit(OPENING_CENTS)

    def opening_cents(self):
        return OPENING_CENTS

    def deposit(self, cents, payer="", memo="", parts=0):
        """`parts` are units below a cent, which a stranger can send."""
        n = self._one("SELECT COUNT(*) FROM received")[0]
        tx = hashlib.sha256(b"d%d" % n).hexdigest()
        self.db.execute(
            "INSERT INTO received(units, tx, payer, memo) VALUES(?,?,?,?)",
            (cents * merkle.UNITS_PER_CENT + parts, tx, payer, memo),
        )
        return tx

    def receiver(self):
        return self._setting("receiver", "")

    def open_receiver(self):
        self._set("receiver", Keypair.random().public_key)

    @property
    def asset(self):
        return "EUR:" + self.receiver()

    def sweep(self):
        return ""  # the practice ledger keeps all money in one place

    def play_customer(self, cents, memo):
        return self.deposit(cents, Keypair.random().public_key, memo)

    # signing
    def batch_root(self, lines):
        return merkle.root([merkle.line_leaf(line, TOKEN) for line in lines])

    @staticmethod
    def _rows(lines):
        return [[[k.hex() for k in p.keys], p.seq, p.payee.hex(), p.cents, p.address] for p in lines]

    def draft(self, action, signers, **args):
        args = {k: v.hex() if isinstance(v, bytes) else v for k, v in args.items()}
        operation = {"action": action, "args": args, "signers": list(signers), "signed": {}, "nonce": time.time_ns()}
        self._apply(self._prepared(operation), dry=True)  # as the simulation does: refused before anyone signs
        return operation

    def payload(self, operation, signer):
        return _json(
            {
                "practice": True,
                "action": operation["action"],
                "args": operation["args"],
                "signer": signer,
                "nonce": operation["nonce"],
            }
        ).encode()

    def unsigned_entry(self, operation, signer):
        return ""

    def add_signature(self, operation, signer, signature):
        _refuse(signer not in operation["signers"], "This signature was not asked from that address.")
        _refuse(signer.startswith("C"), "The practice ledger cannot check contract wallets.")
        try:
            Keypair.from_public_key(signer).verify(signed_digest(self.payload(operation, signer)), signature)
        except BadSignatureError:
            raise LedgerRefused("The signature does not match the address.") from None
        return operation | {"signed": operation["signed"] | {signer: base64.b64encode(signature).decode()}}

    def prepare(self, operation, root=b"", lines=(), batch=()):
        missing = [s for s in operation["signers"] if s not in operation["signed"]]
        _refuse(missing, "A signature is still missing.")
        if not lines:
            return self._prepared(operation)
        prepared = self._prepared(operation | {"pay": {"lines": self._rows(lines), "batch": self._rows(batch)}})
        self._apply(prepared, dry=True)
        return prepared

    def prepare_pay(self, root, lines, batch):
        args = {"root": root.hex(), "lines": self._rows(lines), "batch": self._rows(batch)}
        return self._unsigned("pay", args)

    def _unsigned(self, action, args):
        prepared = self._prepared({"action": action, "args": args, "nonce": time.time_ns()})
        self._apply(prepared, dry=True)  # as a simulation: a refusal is known before anything is sent
        return prepared

    def try_pay(self, root, line, batch, sent, changed_cents=None):
        try:
            self.prepare_pay(root, [replace(line, cents=changed_cents or line.cents)], batch)
        except LedgerRefused as refusal:
            return refusal, ""
        raise LedgerDown("The practice ledger would accept this call.")

    def try_let_in(self, payee):
        own = Keypair.random().public_key
        try:
            self.draft("link", [own], payee=payee, address=own, code=bytes(64))
        except LedgerRefused as refusal:
            return refusal, ""
        raise LedgerDown("The practice ledger would accept this call.")

    def prepare_apply_change(self, payee):
        return self._unsigned("apply_change", {"payee": payee.hex()})

    def _prepared(self, operation):
        body = _json(operation)
        return Prepared(hashlib.sha256(body.encode()).hexdigest(), body, int(time.time()) + 60)

    # sending
    def send(self, prepared):
        if self._one("SELECT 1 FROM tx WHERE hash=?", prepared.tx):
            return
        self._apply(prepared)

    def _apply(self, prepared, dry=False):
        operation = json.loads(prepared.body)
        with self.lock:
            self._one("SELECT 1")
            _refuse(
                self._setting("paused") and operation["action"] not in WHILE_PAUSED, "Payments are paused.", "Paused"
            )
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

    def outcome(self, prepared):
        if self._one("SELECT 1 FROM tx WHERE hash=?", prepared.tx):
            return "done"
        return "dead" if time.time() > prepared.valid_until else "unknown"

    def _approver(self, operation):
        signer = operation["signers"][-1]
        _refuse(
            signer not in self.approvers() or operation["signers"][0] != self.people()[signer],
            "That person may not do this in this company.",
            "NotApprover",
        )
        return signer

    def _do_approve(self, op, tx, root, total, count, expires):
        who = self._approver(op)
        _refuse(expires <= time.time(), "The approval has expired.", "BatchExpired")
        row = self._one("SELECT total, count, expires, approvers, cancelled FROM batch WHERE root=?", root)
        names = [a for a in json.loads(row[3]) if a in self.approvers()] if row else []
        if row and (row[4] or row[2] <= time.time() or not names):
            row, names = None, []  # cancelled, expired, or approved only by people who left: starts from zero
        _refuse(row and row[:3] != (total, count, expires), "This batch was approved with other numbers.")
        _refuse(len(names) > 1, "Two people have approved this batch already.")
        _refuse(who in names, "This person has already approved this batch. Another approver is needed.", "SamePerson")
        if row:
            self.db.execute("UPDATE batch SET approvers=? WHERE root=?", (_json(names + [who]), root))
            return
        needs_two = total > self.left_for_one()
        if not needs_two:
            self.db.execute("INSERT INTO alone VALUES(?,?)", (time.time(), total))
        self.db.execute(
            "INSERT OR REPLACE INTO batch VALUES(?,?,?,?,?,0,?)", (root, total, count, expires, _json([who]), needs_two)
        )

    def _do_repeat(self, op, tx, key, seq, cents, payee):
        who, paid = self._approver(op), self.paid(_raw(key))
        _refuse(not paid.count or seq != paid.last_seq + 1, "The sequence number is not the next one.")
        self.db.execute("INSERT OR REPLACE INTO repeat VALUES(?,?,?,?,?)", (key, seq, cents, payee, who))

    def _do_cancel(self, op, tx, root):
        self._approver(op)
        _refuse(
            not self.db.execute("UPDATE batch SET cancelled=1 WHERE root=? AND NOT cancelled", (root,)).rowcount,
            "This batch is not approved.",
            "BatchNotFound",
        )

    def _do_pause(self, op, tx):
        self._approver(op)
        self._set("resume_vote", None)
        self._set("paused", True)

    def _do_resume(self, op, tx):
        who, first = self._approver(op), self._setting("resume_vote")
        _refuse(not self._setting("paused"), "Payments are not paused.")
        first = first if first == who or first in self.approvers() else None
        _refuse(first == who, "Another approver must agree to start again.")
        self._set("resume_vote", None if first else who)
        self._set("paused", not first)

    def _after(self, remove, add, page):
        """The people after a change, if it is allowed. Someone who was removed can never come back."""
        people = self.people()
        _refuse(remove and remove not in people, "That person may not do this in this company.", "NotApprover")
        known = people.get(add) == page or (add != remove and add in people)
        _refuse(
            not (remove or add) or known or self._one("SELECT 1 FROM removed WHERE address=?", add),
            "This address cannot be used.",
            "BadAddress",
        )
        people.pop(remove, None)
        if add:
            people[add] = page
        _refuse(
            sum(address != page for address, page in people.items()) < 2,
            "At least two approvers must remain.",
            "TooFewApprovers",
        )
        return people

    def _do_approver_request(self, op, tx, remove, add, page):
        who = self._approver(op)
        self._after(remove, add, page)
        waiting = self.approver_change(remove, add, page)
        _refuse(waiting and waiting.ready_at, "This change is already waiting.", "ChangePending")
        _refuse(waiting and waiting.by == who, "A different approver must sign this.", "SamePerson")
        if waiting and waiting.by in self.approvers():
            both, ready = (waiting.by, who), int(time.time()) + self.change_wait
        else:
            both, ready = (who, ""), None
        self.db.execute("INSERT OR REPLACE INTO approver_change VALUES(?,?,?,?,?,?)", (remove, add, page, *both, ready))

    def _forget_change(self, *change):
        self.db.execute('DELETE FROM approver_change WHERE remove=? AND "add"=? AND page=?', change)

    def _do_approver_cancel(self, op, tx, remove, add, page):
        _refuse(self._approver(op) == remove, "A different approver must sign this.", "SamePerson")
        _refuse(not self.approver_change(remove, add, page), "No change is waiting.")
        self._forget_change(remove, add, page)

    def _do_approver_apply(self, op, tx, remove, add, page):
        change = self.approver_change(remove, add, page)
        _refuse(
            not change or not change.ready_at or change.ready_at > time.time(),
            "The waiting time is not over.",
            "TooEarly",
        )
        _refuse(not {change.by, change.second} <= {*self.approvers()}, "Who asked for this has left.", "NotApprover")
        _refuse(add and set(op["signers"]) != {add, page}, "The new person did not sign.")
        self._set("people", self._after(remove, add, page))
        if remove and remove != add:
            self.db.execute("INSERT INTO removed VALUES(?)", (remove,))
        self._forget_change(remove, add, page)

    def prepare_remove_approver(self, remove):
        return self._unsigned("approver_apply", {"remove": remove, "add": "", "page": ""})

    def _do_vouch(self, op, tx, payee, code):
        by = op["signers"][-1]
        _refuse(
            self.people().get(by) != op["signers"][0], "That person may not do this in this company.", "NotApprover"
        )
        self.db.execute("INSERT OR REPLACE INTO vouch VALUES(?,?,?)", (payee, by, code))

    def _do_link(self, op, tx, payee, address, code):
        """`code`: what the holder of the private link signed with the code in it."""
        vouch = self.vouched(_raw(payee))
        _refuse(not vouch, "Nobody of the company said that they ordered from this supplier.", "NotVouched")
        _refuse(vouch.by not in self.people(), "Who ordered from this supplier has left.", "NotApprover")
        try:
            key = Keypair.from_raw_ed25519_public_key(_raw(vouch.code))
            key.verify(merkle.code_message(TOKEN, _raw(payee), address), _raw(code))
        except BadSignatureError:
            raise LedgerRefused("This does not come from the link that the company sent.") from None
        _refuse(vouch.by == address, "The supplier cannot be who ordered.", "SamePerson")
        _refuse(op["signers"] != [address], "The supplier did not sign.")
        self.db.execute("DELETE FROM vouch WHERE payee=?", (payee,))
        if self.payee(_raw(payee)):
            return self._start_change(payee, address, vouch.by)
        self.db.execute("INSERT INTO payee(hash, address, linked_by) VALUES(?,?,?)", (payee, address, vouch.by))

    def _do_accept_token(self, op, tx, address):
        self._set("token:" + address, True)

    def needs_token(self, address):
        return not self._setting("token:" + address, False)

    def _start_change(self, payee, new, by):
        address, waiting = self._one("SELECT address, next FROM payee WHERE hash=?", payee)
        _refuse(new == address, "There is no other address to change.", "BadAddress")
        _refuse(waiting, "Another change is already waiting.", "ChangePending")
        ready = int(time.time()) + self.change_wait
        self.db.execute("UPDATE payee SET next=?, asked_by=?, ready=? WHERE hash=?", (new, by, ready, payee))

    def _do_request_change(self, op, tx, payee, new):
        _refuse(op["signers"] != [self.payee(_raw(payee))], "Only the supplier's present address can ask for this.")
        self._start_change(payee, new, op["signers"][0])

    def _do_apply_change(self, op, tx, payee):
        change = self.change(_raw(payee))
        _refuse(not change or change.ready_at > time.time(), "The waiting time is not over.", "TooEarly")
        old = self.payee(_raw(payee))
        _refuse(
            change.by != old and change.by not in self.people(),
            "Who ordered from this supplier has left.",
            "NotApprover",
        )
        # After the supplier's own change, who vouched for the supplier at first still counts.
        self.db.execute(
            "UPDATE payee SET linked_by=CASE WHEN asked_by=address THEN linked_by ELSE asked_by END, address=next,"
            " next=NULL, asked_by=NULL, ready=NULL WHERE hash=?",
            (payee,),
        )

    def _do_cancel_change(self, op, tx, payee):
        if op["signers"][0] != self.payee(_raw(payee)):
            self._approver(op)
        _refuse(not self.change(_raw(payee)), "No change is waiting.")
        self.db.execute("UPDATE payee SET next=NULL, asked_by=NULL, ready=NULL WHERE hash=?", (payee,))

    def _do_pay(self, op, tx, root, lines, batch):
        row = self._one("SELECT total, count, expires, approvers, cancelled, needs_two FROM batch WHERE root=?", root)
        _refuse(not row or row[4], "This batch is not approved.", "BatchNotFound")
        _refuse(row[2] <= time.time(), "The approval has expired.", "BatchExpired")
        approvers = [a for a in json.loads(row[3]) if a in self.approvers()]
        _refuse(len(approvers) < (2 if row[5] else 1), "This batch needs a second approver.", "SecondApprovalNeeded")
        frozen = [
            PayLine(tuple(_raw(k) for k in keys), seq, _raw(payee), cents, address)
            for keys, seq, payee, cents, address in batch
        ]
        _refuse(
            self.batch_root(frozen).hex() != root or any(line not in batch for line in lines),
            "A line was changed after approval.",
            "LineNotInBatch",
        )
        for keys, seq, payee, cents, address in lines:
            _refuse(
                self.payee(_raw(payee)) != address,
                "The supplier's address changed after approval. Make a new batch.",
            )
            _refuse(
                approvers == [self.linked_by(_raw(payee))],
                "Who ordered from this supplier cannot pay it alone.",
                "OnlyLinkerApproved",
            )
            _refuse(self.needs_token(address), "The supplier's wallet does not accept this token yet.")
            _refuse(seq > 1 and len(keys) > 1, "Several invoices can be paid together only once.", "BadSequence")
            _refuse(
                any(seq != self.paid(_raw(k)).last_seq + 1 for k in keys),
                "This invoice was already paid.",
                "AlreadyPaid",
            )
            allowed = "SELECT approver FROM repeat WHERE key=? AND seq=? AND cents=? AND payee=?"
            _refuse(
                seq > 1
                and not {*(self._one(allowed, keys[0], seq, cents, payee) or ())}
                & {*self.approvers()} - {approvers[0]},
                "Paying this invoice again was not approved.",
            )
            _refuse(cents > self.balance(), "There is not enough money in the account.")
            self.db.executemany(
                "INSERT INTO payment VALUES(?,?,?,?,?,?,?)",
                [(k, seq, cents, payee, tx, len(keys), k == keys[0]) for k in keys],
            )

    # reading
    def paid(self, key):
        return Paid(
            *self._one(
                "SELECT COALESCE(SUM(cents),0), COUNT(*), COALESCE(MAX(seq),0),"
                " COALESCE(MAX(CASE WHEN seq=1 THEN joined END),0) FROM payment WHERE key=?",
                key.hex(),
            )
        )

    def payee(self, payee):
        row = self._one("SELECT address FROM payee WHERE hash=?", payee.hex())
        return row[0] if row else None

    def linked_by(self, payee):
        row = self._one("SELECT linked_by FROM payee WHERE hash=?", payee.hex())
        return row[0] if row else None

    def batch(self, root):
        row = self._one(
            "SELECT total, count, expires, approvers, cancelled, needs_two FROM batch WHERE root=?", root.hex()
        )
        return row and BatchView(
            *row[:3],
            tuple(a for a in json.loads(row[3]) if a in self.approvers()),
            not row[4] and row[2] > time.time(),
            bool(row[5]),
        )

    def people(self):
        return self._setting("people", {})

    def vouched(self, payee):
        row = self._one("SELECT by, code FROM vouch WHERE payee=?", payee.hex())
        return row and Vouch(*row)

    def approver_change(self, *change):
        sql = 'SELECT asked_by, ready, second FROM approver_change WHERE remove=? AND "add"=? AND page=?'
        row = self._one(sql, *change)
        return row and ApproverChange(*row)

    def left_for_one(self):
        return (
            self._setting("limit")
            - self._one("SELECT COALESCE(SUM(total),0) FROM alone WHERE at>?", time.time() - self.window)[0]
        )

    def change(self, payee):
        row = self._one("SELECT next, asked_by, ready FROM payee WHERE hash=? AND next IS NOT NULL", payee.hex())
        return row and Change(*row)

    def paused(self):
        return bool(self._setting("paused"))

    def find_payment(self, payee, key, seq):
        row = self._one("SELECT tx FROM payment WHERE key=? AND seq=?", key.hex(), seq)
        return row[0] if row else ""

    def balance(self):
        """A line with several keys is one payment; its first key (first = 1) stands for the money."""
        return (
            self._one("SELECT COALESCE(SUM(units),0) FROM received")[0] // merkle.UNITS_PER_CENT
            - self._one("SELECT COALESCE(SUM(cents),0) FROM payment WHERE first=1")[0]
        )

    def holds(self, address):
        """What a wallet got from this company. Nobody spends in practice."""
        paid = "SELECT COALESCE(SUM(p.cents),0) FROM payment p JOIN payee s ON s.hash=p.payee WHERE p.first=1 AND s.address=?"
        return self._one(paid, address)[0]

    def has_backup(self, wallet):
        return self._setting("backup:" + wallet, False)

    def deposits(self, cursor):
        self._check_network()
        rows = self.db.execute(
            "SELECT id, units, tx, payer, memo FROM received WHERE id>? ORDER BY id", (int(cursor or 1),)
        ).fetchall()  # 1 is the opening balance
        return [Received(f"deposit-{i}", *rest) for i, *rest in rows], str(rows[-1][0]) if rows else cursor
