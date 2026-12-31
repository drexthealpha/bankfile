"""Durable storage. SQLite in WAL mode with full sync, so a line written before a send survives a power cut."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path
    from sqlite3 import Connection, Row

    from .ledger import Paid

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('preparer','approver','colleague')), password TEXT NOT NULL, address TEXT UNIQUE,
  page TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  nonce TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_failures(name TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, digest TEXT NOT NULL, filename TEXT NOT NULL,
  msg_id TEXT NOT NULL, version TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('open','refused','columns')), mapping TEXT,
  code TEXT, reason TEXT, notes TEXT NOT NULL DEFAULT '[]', raw BLOB NOT NULL, uploaded_by TEXT NOT NULL,
  uploaded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS suppliers(id TEXT PRIMARY KEY, name TEXT NOT NULL, payee_hash TEXT UNIQUE NOT NULL,
  address TEXT, state TEXT NOT NULL CHECK(state IN ('new','invited','linked')), new_address TEXT,
  records_lost INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS accounts(account TEXT PRIMARY KEY, supplier_id TEXT NOT NULL REFERENCES suppliers(id));
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, who TEXT NOT NULL, supplier TEXT NOT NULL, cents INTEGER NOT NULL,
  contact TEXT NOT NULL, signature TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, last_file INTEGER NOT NULL,
  account TEXT REFERENCES suppliers(id));
CREATE TABLE IF NOT EXISTS invites(token TEXT PRIMARY KEY, supplier_id TEXT NOT NULL REFERENCES suppliers(id),
  expires INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS wallets(token TEXT PRIMARY KEY, line_id INTEGER NOT NULL REFERENCES lines(id),
  code TEXT NOT NULL, expires INTEGER NOT NULL, address TEXT NOT NULL DEFAULT '', said TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS fees(at INTEGER NOT NULL, what TEXT NOT NULL, wallet TEXT NOT NULL, tx TEXT NOT NULL, stroops INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id),
  root TEXT NOT NULL, total INTEGER NOT NULL, count INTEGER NOT NULL, expires INTEGER NOT NULL,
  approvals_needed INTEGER NOT NULL, created_by TEXT NOT NULL, problem TEXT, linkers TEXT NOT NULL DEFAULT '[]',
  state TEXT NOT NULL CHECK(state IN ('waiting','approved','done','expired','cancelled')));
CREATE TABLE IF NOT EXISTS approvals(batch_id INTEGER NOT NULL REFERENCES batches(id), address TEXT NOT NULL,
  who TEXT NOT NULL, tx TEXT, PRIMARY KEY(batch_id, address));
CREATE TABLE IF NOT EXISTS lines(id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id),
  number INTEGER NOT NULL, payment_info_id TEXT, instruction_id TEXT, end_to_end_id TEXT, name TEXT, account TEXT,
  account_is_iban INTEGER, amount_text TEXT, cents INTEGER, currency TEXT, reference TEXT,
  part INTEGER NOT NULL DEFAULT 0, original_text TEXT NOT NULL DEFAULT '',
  shape TEXT NOT NULL CHECK(shape IN ('none','one','list','many','unclear','text')), date TEXT, cleared TEXT NOT NULL DEFAULT '[]',
  state TEXT NOT NULL CHECK(state IN ('ready','held','refused','batched','sending','paid')),
  code TEXT, hold TEXT, reason TEXT NOT NULL DEFAULT '',
  supplier_id TEXT, key TEXT, keys TEXT NOT NULL DEFAULT '[]', remittance TEXT NOT NULL DEFAULT '[]', seq INTEGER, repeat_by TEXT,
  batch_id INTEGER REFERENCES batches(id), tx TEXT, UNIQUE(file_id, number, part));
CREATE TABLE IF NOT EXISTS line_keys(line_id INTEGER NOT NULL REFERENCES lines(id) ON DELETE CASCADE, key TEXT NOT NULL,
  PRIMARY KEY(line_id, key));
CREATE INDEX IF NOT EXISTS lines_by_key ON line_keys(key);
CREATE TABLE IF NOT EXISTS batch_lines(batch_id INTEGER NOT NULL REFERENCES batches(id), position INTEGER NOT NULL,
  line_id INTEGER NOT NULL REFERENCES lines(id), frozen TEXT NOT NULL, PRIMARY KEY(batch_id, position));
CREATE TABLE IF NOT EXISTS sends(id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id),
  tx TEXT UNIQUE NOT NULL, body TEXT NOT NULL, valid_until INTEGER NOT NULL, line_ids TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('sending','done','failed','lost')));
CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('payment','deposit')),
  cents INTEGER NOT NULL CHECK(cents > 0), line_id INTEGER REFERENCES lines(id), tx TEXT NOT NULL,
  event TEXT UNIQUE NOT NULL, at TEXT NOT NULL, statement_id INTEGER REFERENCES statements(id),
  payer TEXT NOT NULL DEFAULT '', memo TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS statements(id INTEGER PRIMARY KEY, opening INTEGER NOT NULL, closing INTEGER NOT NULL,
  xml BLOB NOT NULL, made_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS signings(id TEXT PRIMARY KEY, purpose TEXT NOT NULL, subject TEXT NOT NULL,
  operation TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS approver_changes(remove TEXT NOT NULL, added TEXT NOT NULL, page TEXT NOT NULL,
  PRIMARY KEY(remove, added, page));
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, at TEXT NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None).isoformat()


class Store:
    """One connection, one lock. Every change goes through `change()`, which commits all of it or none of it."""

    def __init__(self, path: Path) -> None:
        self.lock = threading.RLock()
        self._depth = 0
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        known = {row["name"] for row in self.db.execute("PRAGMA table_info(movements)")}
        for column in {"payer", "memo"} - known:  # a database from before customers could pay
            self.db.execute(f"ALTER TABLE movements ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def change(self) -> Iterator[Connection]:
        with self.lock:
            if self._depth:  # already inside a change: join it
                yield self.db
                return
            self.db.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            finally:
                self._depth = 0

    def all(self, sql: str, *args: Any) -> list:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, *args: Any) -> Row | None:
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    def run(self, sql: str, *args: Any) -> Any:
        with self.change() as db:
            return db.execute(sql, args)

    def get(self, name: str, default: int | list | None = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE name=?", name)
        return json.loads(row["value"]) if row else default

    def put(self, name: str, value: Any) -> None:
        self.run(
            "INSERT INTO settings VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            name,
            json.dumps(value),
        )

    def note(self, who: str, what: str) -> None:
        """The log a finance reviewer reads: who did what, and when."""
        self.run("INSERT INTO log(at, who, what) VALUES(?,?,?)", now(), who, what)


def _moved(db: Any, line: Row, cents: int, tx: str) -> None:
    """The first payment of a bill and the parts of it that were paid before or after: `cents` is all of them together
    until now. The unique event stops a second record of the same payment."""
    first = line["seq"] in (None, 1)
    same = "SELECT COALESCE(SUM(cents),0) FROM movements WHERE event=? OR event LIKE ?"
    known = db.execute(same, (f"{line['key']}:1", f"{line['key']}:1:%")).fetchone()[0] if first else 0
    if cents > known:
        event = f"{line['key']}:1:{cents}" if first else f"{line['key']}:{line['seq']}"
        row = (cents - known, line["id"], tx or "no longer listed by the ledger service", event, now())
        db.execute("INSERT INTO movements(kind, cents, line_id, tx, event, at) VALUES('payment',?,?,?,?,?)", row)


def record_part(store: Store, line: Row, cents: int, tx: str = "") -> None:
    """A part of a bill was paid apart from the rest. `cents`: all that the bill took out of the account until now."""
    with store.change() as db:
        _moved(db, line, cents, tx)


def record_paid(store: Store, line_id: int, tx: str, paid: Paid | None = None, kept: int = 0) -> None:
    """One paid line and its movement, together. `paid`: the ledger's record, as an early payment may be less. `kept`: cents
    that the contract still keeps for somebody whose wallet did not take its part."""
    with store.change() as db:
        line = db.execute("SELECT * FROM lines WHERE id=?", (line_id,)).fetchone()
        tx = tx or "no longer listed by the ledger service"
        db.execute("UPDATE lines SET state='paid', hold=NULL, code='', reason='', tx=? WHERE id=?", (tx, line_id))
        _moved(db, line, (paid.total if paid and line["seq"] == 1 else line["cents"]) - kept, tx)
