"""Private links and wallets, kept in one SQLite file.

A link is stored only as a hash. It belongs to one supplier, makes at most one
wallet, takes one confirmation, and expires.
"""

import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time

INVITE_SECONDS = 7 * 24 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS invites (
    code_hash TEXT PRIMARY KEY, payee TEXT NOT NULL, supplier TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('link', 'change')),
    expires REAL NOT NULL, state TEXT NOT NULL DEFAULT 'open', passkey TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_invite ON invites(payee) WHERE state = 'open';
CREATE TABLE IF NOT EXISTS wallets (
    passkey TEXT PRIMARY KEY, payee TEXT NOT NULL, wallet TEXT UNIQUE,
    tx TEXT NOT NULL, ledger INTEGER, sent_at REAL NOT NULL,
    skipped_backup INTEGER NOT NULL DEFAULT 0,
    link_request TEXT, signed_link TEXT, confirmed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS calls (
    wallet TEXT NOT NULL, what TEXT NOT NULL, tx TEXT NOT NULL, stroops INTEGER NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Refused(Exception):
    """A request this server will not serve. The text is safe to show."""


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()  # codes are 192 random bits


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;" + SCHEMA)

    def _run(self, sql: str, *args) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    def _one(self, sql: str, *args) -> dict | None:
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return dict(row) if row else None

    # ---- Links ----

    def new_invite(self, supplier: str, payee: bytes, kind: str, fresh: bool, seconds=INVITE_SECONDS) -> str:
        """Makes a link and cancels the supplier's earlier one. A supplier who
        made a wallet but was never linked carries on with it, unless `fresh`."""
        code = secrets.token_urlsafe(24)
        unfinished = None if fresh or kind == "change" else self._one(
            "SELECT passkey FROM wallets WHERE payee=? AND wallet IS NOT NULL ORDER BY sent_at DESC", payee.hex())
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("UPDATE invites SET state='replaced' WHERE payee=? AND state='open'", (payee.hex(),))
            self._db.execute("INSERT INTO invites VALUES (?,?,?,?,?,'open',?)",
                             (_hash(code), payee.hex(), supplier, kind, time.time() + seconds,
                              unfinished and unfinished["passkey"]))
        return code

    def invite(self, code: str) -> dict:
        row = self._one("SELECT * FROM invites WHERE code_hash=?", _hash(code))
        if row and row["state"] == "used":
            raise Refused("This link has been used. Open this site without it to use your wallet.")
        if row is None or row["state"] != "open" or time.time() > row["expires"]:
            raise Refused("This link is not valid. Ask the company for a new one.")
        return row

    def use(self, invite: dict) -> None:
        if not self._run("UPDATE invites SET state='used' WHERE code_hash=? AND state='open'", invite["code_hash"]):
            raise Refused("This link has been used.")

    # ---- Wallets ----

    def start_wallet(self, invite: dict, passkey: str, tx: str) -> None:
        """Written before the wallet is sent to the network, so that a crash
        cannot lose it or let the link make a second one."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            claimed = self._db.execute(
                "UPDATE invites SET passkey=? WHERE code_hash=? AND state='open' AND passkey IS NULL",
                (passkey, invite["code_hash"])).rowcount
            if not claimed:
                raise Refused("This link has already made its wallet.")
            self._db.execute("INSERT INTO wallets (passkey, payee, tx, sent_at) VALUES (?,?,?,?)",
                             (passkey, invite["payee"], tx, time.time()))

    def finish_wallet(self, passkey: str, wallet: str, ledger: int) -> None:
        self._run("UPDATE wallets SET wallet=?, ledger=? WHERE passkey=?", wallet, ledger, passkey)

    def drop_wallet(self, passkey: str) -> None:
        """The network never made it, so the link may try again."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("DELETE FROM wallets WHERE passkey=? AND wallet IS NULL", (passkey,))
            self._db.execute("UPDATE invites SET passkey=NULL WHERE passkey=?", (passkey,))

    def wallet(self, passkey: str | None) -> dict | None:
        return self._one("SELECT * FROM wallets WHERE passkey=?", passkey)

    def wallet_at(self, address: str) -> dict | None:
        return self._one("SELECT * FROM wallets WHERE wallet=?", address)

    def confirmed_wallet(self, payee: bytes) -> dict | None:
        return self._one("SELECT * FROM wallets WHERE payee=? AND confirmed=1 ORDER BY sent_at DESC", payee.hex())

    def skip_backup(self, passkey: str) -> None:
        self._run("UPDATE wallets SET skipped_backup=1 WHERE passkey=?", passkey)

    def save_link_request(self, passkey: str, entries: list) -> None:
        self._run("UPDATE wallets SET link_request=? WHERE passkey=?", json.dumps(entries), passkey)

    def confirm(self, invite: dict, signed: str | None) -> None:
        with self._lock:
            self.use(invite)
            self._run("UPDATE wallets SET signed_link=?, confirmed=1 WHERE passkey=?", signed, invite["passkey"])

    # ---- Sponsored calls ----

    def record_call(self, wallet: str, what: str, tx: str, stroops: int) -> None:
        self._run("INSERT INTO calls VALUES (?,?,?,?,?)", wallet, what, tx, stroops, time.time())

    def calls_today(self, wallet: str) -> int:
        return self._one("SELECT count(*) AS n FROM calls WHERE wallet=? AND at>?", wallet, time.time() - 86400)["n"]

    def calls(self, wallet: str) -> list[tuple]:
        with self._lock:
            return [tuple(r) for r in self._db.execute(
                "SELECT what, tx, stroops FROM calls WHERE wallet=? ORDER BY at", (wallet,))]

    # ---- The site's name ----

    def check_site(self, name: str, accept_change: bool) -> None:
        """Passkeys only work under the name they were made at."""
        old = self._one("SELECT value FROM settings WHERE name='site'")
        if old and old["value"] != name and not accept_change:
            count = self._one("SELECT count(*) AS n FROM wallets WHERE wallet IS NOT NULL")["n"]
            raise Refused(f"{count} supplier wallets were made at {old['value']}. Their passkeys will not work at "
                          f"{name}: only suppliers with a backup could still reach their money.")
        self._run("INSERT OR REPLACE INTO settings VALUES ('site', ?)", name)
