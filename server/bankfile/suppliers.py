"""Suppliers, their private links and their addresses."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from typing import TYPE_CHECKING, Any

from stellar_sdk import Keypair
from stellar_sdk.exceptions import BadSignatureError

from . import rules
from .core import DAY, Part, Problem, ask_ledger
from .ledger.merkle import code_message

if TYPE_CHECKING:
    from sqlite3 import Row

    from .batches import Batches
    from .core import Shared
    from .judging import Judging
    from .sending import Sending
    from .signing import Requests

INVITE_DAYS = 7
WALLET_DAYS, MOST_WALLETS = 30, 20  # how long a link to make a wallet works, and how many one bill can have


def _hash(token: str) -> str:
    """Links are kept only like this, so a copy of the database does not reveal them."""
    return hashlib.sha256(token.encode()).hexdigest()


class Suppliers(Part):
    def of_account(self, account: str, name: str) -> Row:
        row = self.store.one(
            "SELECT s.* FROM suppliers s JOIN accounts a ON a.supplier_id=s.id WHERE a.account=?", account
        )
        if row:
            return row
        with self.store.change() as db:
            payee = rules.payee_hash(self.company.salt, self.company.id, account).hex()
            db.execute("INSERT INTO suppliers(id, name, payee_hash, state) VALUES(?,?,?,'new')", (account, name, payee))
            db.execute("INSERT INTO accounts VALUES(?,?)", (account, account))
        return self.store.one("SELECT * FROM suppliers WHERE id=?", account)

    def get(self, supplier_id: str) -> Row:
        row = self.store.one("SELECT * FROM suppliers WHERE id=?", supplier_id)
        if not row:
            raise Problem("There is no such supplier.")
        return row

    def invite(self, user: Row, supplier_id: str, order: Row) -> str:
        """Make a private page for a supplier. It ends the supplier's earlier one."""
        token = secrets.token_urlsafe(32)
        with self.store.change():
            self.store.run("DELETE FROM invites WHERE supplier_id=?", supplier_id)
            self.store.run(
                "INSERT INTO invites(token, supplier_id, expires) VALUES(?,?,?)",
                *(_hash(token), supplier_id, int(time.time()) + INVITE_DAYS * DAY),
            )
            self.store.run("UPDATE suppliers SET state='invited' WHERE id=? AND state='new'", supplier_id)
            self.store.note(user["name"], f"ordered from {order['supplier']} and made a link for {order['contact']}")
        return token

    def is_asked(self, supplier_id: str) -> bool:
        """Whether this supplier has a link that still works and was not used yet."""
        ask = "SELECT 1 FROM invites WHERE supplier_id=? AND used=0 AND expires>?"
        return bool(self.store.one(ask, supplier_id, int(time.time())))

    def is_used(self, token: str) -> bool:
        return bool(self.store.one("SELECT 1 FROM invites WHERE token=? AND used=1", _hash(token)))

    def invited(self, token: str) -> tuple[Row, Row]:
        """(invite, supplier) for a link that is still good: one supplier, one new wallet, one confirmation."""
        row = self.store.one("SELECT * FROM invites WHERE token=? AND expires>?", _hash(token), int(time.time()))
        if row and row["used"]:
            raise Problem(
                "This link has been used. If you made a wallet with it, open the wallet page without the link."
            )
        if not row:
            raise Problem("This link is no longer valid. Ask the company for a new one.")
        return row, self.get(row["supplier_id"])

    def paid_bills(self, token: str) -> list[Row] | None:
        """What a supplier whose link was used has been paid. None while the link still waits."""
        invite = self.store.one("SELECT supplier_id FROM invites WHERE token=? AND used=1", _hash(token))
        if not invite:
            return None
        return self.store.all(
            "SELECT l.id, l.reference, SUM(m.cents) AS cents, l.keys, MAX(m.at) AS at, l.tx FROM lines l JOIN movements m"
            " ON m.line_id=l.id WHERE l.supplier_id=? AND l.state='paid' GROUP BY l.id ORDER BY MAX(m.id) DESC",
            invite["supplier_id"],
        )

    def waiting_bills(self, token: str) -> list:
        """The supplier's approved bills that are not due yet."""
        return self.store.all(
            "SELECT l.id, l.reference, l.cents, l.date, l.key FROM lines l JOIN batches b ON b.id=l.batch_id"
            " JOIN invites i ON i.supplier_id=l.supplier_id WHERE i.token=? AND l.state='batched' AND b.state='approved'"
            " ORDER BY l.date",
            _hash(token),
        )

    def use_invite(self, token: str, supplier: Row, what: str) -> None:
        self.store.run("UPDATE invites SET used=1 WHERE token=?", _hash(token))
        self.store.note(f"supplier {supplier['name']}", what)


class SupplierPage(Part):
    """What a supplier says on the page behind the private link, and what becomes of it."""

    def __init__(
        self,
        shared: Shared,
        suppliers: Suppliers,
        requests: Requests,
        sending: Sending,
        judging: Judging,
        batches: Batches,
    ) -> None:
        super().__init__(shared)
        self.batches = batches
        self.suppliers, self.requests, self.sending, self.judging = suppliers, requests, sending, judging

    def next(self, token: str, address: str, code: bytes, lost: bool = False) -> dict:
        """What the supplier must sign next: first accept the token if needed, then where to be paid. `code`: what the
        supplier's page signed with the code in the link. `lost`: the supplier no longer has the old wallet."""
        _, supplier = self.suppliers.invited(token)
        address = rules.stellar_address(address)
        if not address:
            raise Problem("This is not a Stellar address. It starts with G or C.")
        payee = bytes.fromhex(supplier["payee_hash"])
        if ask_ledger(self.ledger.needs_token, address):
            operation = ask_ledger(self.ledger.draft, "accept_token", [address], address=address)
            return self.requests.make("accept_token", supplier["id"], operation, address)
        current = ask_ledger(self.ledger.payee, payee)
        if current == address:
            raise Problem("You are paid at this address already.")
        if current and not lost:
            operation = ask_ledger(self.ledger.draft, "request_change", [current], payee=payee, new=address)
            return self.requests.make("request_change", supplier["id"], operation, current)
        operation = ask_ledger(self.ledger.draft, "link", [address], payee=payee, address=address, code=code)
        return self.requests.make("link", supplier["id"], operation, address)

    def signed(self, token: str, signing_id: str, address: str, signature: bytes) -> tuple[str, str]:
        """Returns ('next' when another signature is needed, else 'done', transaction)."""
        _, supplier = self.suppliers.invited(token)
        asked = self.store.one("SELECT * FROM signings WHERE id=? AND subject=?", signing_id, supplier["id"])
        if not asked:
            raise Problem("This request is too old. Start again.")
        row, operation = self.requests.take(signing_id, {address: signature})
        tx = self.sending.send_and_wait(operation)
        if row["purpose"] == "accept_token":
            return "next", tx
        self.suppliers.use_invite(token, supplier, "said where to be paid, with the supplier's own wallet")
        now_paid_at = ask_ledger(self.ledger.payee, bytes.fromhex(supplier["payee_hash"]))
        self.store.run("UPDATE suppliers SET address=?, state='linked' WHERE id=?", now_paid_at, supplier["id"])
        self.judging.check_lines()
        return "done", tx

    def about_bill(self, token: str, line_id: int, cents: int = 0, to: str = "", waits: bool = False) -> dict:
        """The supplier pays its own supplier `to` with `cents` of an approved bill before its day, for it to sign. 0 is
        all that is left. `waits`: that part may wait for the money."""
        if line_id not in [bill["id"] for bill in self.suppliers.waiting_bills(token)]:
            raise Problem("This bill does not wait for its day any more.")
        to = rules.stellar_address(to)
        if not to:
            raise Problem("This is not a Stellar address. It starts with G or C.")
        if ask_ledger(self.ledger.needs_token, to):
            raise Problem("That wallet does not accept this money yet. Its owner must add it first.")
        bill = next(b for b in self.suppliers.waiting_bills(token) if b["id"] == line_id)
        left = bill["cents"] - sum(part["cents"] for part in self.batches.passed_on(line_id))
        if left and not 0 <= cents <= left:
            raise Problem(f"At most {rules.money(left)} of this bill is left.")
        if left and (cents or left) > (room := self.batches.room(line_id)):
            raise Problem(f"{self.company.name} lets you use at most {rules.money(room)} of its bills now.")
        action, cents = "assign_waiting" if waits else "assign", cents or left
        operation = self.batches.draft_bill(action, None, line_id, address=to, cents=cents)
        return self.requests.make(action, f"{_hash(token)}|{line_id}|{to} {cents}", operation, operation["signers"][0])

    def signed_bill(self, token: str, signing_id: str, address: str, signature: bytes) -> str:
        asked = self.store.one(
            "SELECT * FROM signings WHERE id=? AND purpose IN ('assign','assign_waiting')", signing_id
        )
        link, line_id, said = asked["subject"].split("|") if asked else ("", "0", "")
        if link != _hash(token):
            raise Problem("This request is too old. Start again.")
        tx = self.sending.send_and_wait(self.requests.take(signing_id, {address: signature})[1])
        to, cents = said.split()
        self.batches.read_parts(int(line_id))
        self.store.note("a supplier", f"paid {to} with {rules.money(int(cents))} of its bill, line {line_id}")
        return tx

    def about_part(self, key: str, owner: str, to: str, cents: int) -> dict:
        """Whoever got a part of a bill pays `to` with `cents` of it, for the owner to sign."""
        line = self.batches.of_key(key)
        if not line:
            raise Problem("There is no such bill.")
        to = rules.stellar_address(to)
        if not to:
            raise Problem("This is not a Stellar address. It starts with G or C.")
        if ask_ledger(self.ledger.needs_token, to):
            raise Problem("That wallet does not accept this money yet. Its owner must add it first.")
        operation = ask_ledger(
            self.ledger.draft, "pass_on", [owner], keys=json.loads(line["keys"]), address=to, cents=cents
        )
        return self.requests.make("pass_on", f"{line['id']}|{to}|{cents}", operation, owner)

    def signed_part(self, signing_id: str, address: str, signature: bytes) -> str:
        asked = self.store.one("SELECT * FROM signings WHERE id=? AND purpose='pass_on'", signing_id)
        if not asked:
            raise Problem("This request is too old. Start again.")
        tx = self.sending.send_and_wait(self.requests.take(signing_id, {address: signature})[1])
        line_id, to, cents = asked["subject"].split("|")
        self.batches.read_parts(int(line_id))
        self.store.note(address, f"paid {to} with {rules.money(int(cents))} of its part, line {line_id}")
        return tx

    def follow(self, key: str, company: str, batch: str, lines: str) -> None:
        """A company that is paid with this bill at its own contract pays its own approved bills in the same transaction."""
        line = self.batches.of_key(key)
        if not line or company not in self.batches.read_parts(line["id"])[1].parts:
            raise Problem("Only a company that has a part of this bill can do this.")
        root = self.store.one("SELECT root FROM batches WHERE id=?", line["batch_id"])["root"]
        ask_ledger(self.ledger.follow, bytes.fromhex(root), company, batch, lines)
        self.store.note(company, f"pays its own supplier in the same payment, line {line['id']}")

    # A company further down has no wallet yet: who pays it sends it a link. It makes one there, and its address comes back.
    def ask_wallet(self, line_id: int, code: str) -> Any:
        """A link for a company that is paid with this bill. `code`: the open half of the code in the link."""
        if not re.fullmatch("[0-9a-f]{64}", code):
            raise Problem("The code of the link is not readable.")
        if self.store.one("SELECT COUNT(*) AS n FROM wallets WHERE line_id=?", line_id)["n"] >= MOST_WALLETS:
            raise Problem(f"This bill has {MOST_WALLETS} such links already.")
        token = secrets.token_urlsafe(32)
        self.store.run(
            "INSERT INTO wallets(token, line_id, code, expires) VALUES(?,?,?,?)",
            *(_hash(token), line_id, code, int(time.time()) + WALLET_DAYS * DAY),
        )
        return token

    def wallet(self, token: str) -> Any:
        """What became of such a link, and the bill that it is for."""
        found = self.store.one(
            "SELECT w.*, l.key FROM wallets w JOIN lines l ON l.id=w.line_id WHERE w.token=?", _hash(token)
        )
        if not found or (not found["address"] and found["expires"] < time.time()):
            raise Problem("This link is no longer valid. Ask the company that sent it for a new one.")
        return found

    def next_wallet(self, token: str, address: str, said: bytes) -> Any:
        """What the new wallet must sign to accept the money, or None when it accepts it already. `said`: the address,
        signed with the code in the link, so that this server cannot put another one in its place."""
        link, address = self.wallet(token), rules.stellar_address(address)
        if link["address"]:
            raise Problem("This link has been used.")
        if not address:
            raise Problem("This is not a Stellar address. It starts with G or C.")
        try:
            code = Keypair.from_raw_ed25519_public_key(bytes.fromhex(link["code"]))
            code.verify(code_message(self.ledger.address, b"", address), said)
        except (BadSignatureError, ValueError):
            raise Problem("This does not come from the link that you were sent.") from None
        proof = base64.b64encode(said).decode()
        if ask_ledger(self.ledger.needs_token, address):
            operation = ask_ledger(self.ledger.draft, "accept_token", [address], address=address)
            return self.requests.make("new_wallet", f"{_hash(token)}|{proof}", operation, address)
        self._take_wallet(_hash(token), address, proof)

    def signed_wallet(self, token: str, signing_id: str, address: str, signature: bytes) -> Any:
        asked = self.store.one("SELECT * FROM signings WHERE id=? AND purpose='new_wallet'", signing_id)
        link, proof = asked["subject"].split("|") if asked else ("", "")
        if link != _hash(token):
            raise Problem("This request is too old. Start again.")
        tx = self.sending.send_and_wait(self.requests.take(signing_id, {address: signature})[1])
        self._take_wallet(link, address, proof)
        return tx

    def _take_wallet(self, link: Any, address: str, proof: Any) -> None:
        self.store.run("UPDATE wallets SET address=?, said=? WHERE token=? AND address=''", address, proof, link)
        self.store.note(address, "made a wallet behind a link from the company that pays it")

    def attach_account(self, who: str, account: str, supplier_id: str) -> None:
        """A supplier we know now uses another bank account number. The Stellar address does not change."""
        old = self.store.one("SELECT * FROM suppliers WHERE id=?", account)
        target = self.store.one("SELECT * FROM suppliers WHERE id=?", supplier_id)
        if not old or not target or account == supplier_id or old["state"] == "linked":
            raise Problem("Only an account without a linked address can be added to another supplier.")
        with self.store.change() as db:
            db.execute("UPDATE accounts SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("UPDATE lines SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("UPDATE orders SET account=? WHERE account=?", (supplier_id, account))
            db.execute("DELETE FROM invites WHERE supplier_id=?", (account,))
            db.execute("DELETE FROM suppliers WHERE id=?", (account,))
            self.store.note(who, f"added account ending {account[-4:]} to supplier {target['name']}")
        self.judging.check_lines()

    def finish_changes(self) -> None:
        """Apply changes of addresses whose waiting time is over."""
        for supplier in self.store.all("SELECT * FROM suppliers WHERE state='linked'"):
            payee = bytes.fromhex(supplier["payee_hash"])
            change = self.ledger.change(payee)
            if change and change.ready_at and change.ready_at <= time.time():
                with self.shared.one_at_a_time:
                    self.sending.send_and_wait(prepared=self.ledger.prepare_apply_change(payee))
                self.store.run("UPDATE suppliers SET address=? WHERE id=?", self.ledger.payee(payee), supplier["id"])
                self.store.note("server", f"used the new address of {supplier['name']} after the waiting time")
