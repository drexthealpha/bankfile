"""Suppliers, their private links and their addresses."""

import hashlib
import json
import secrets
import time

from . import rules
from .core import DAY, Problem

INVITE_DAYS = 7


def _hash(token):
    """Links are kept only like this, so a copy of the database does not reveal them."""
    return hashlib.sha256(token.encode()).hexdigest()


class Suppliers:
    def _supplier_of(self, account, name):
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

    def attach_account(self, who, account, supplier_id):
        """A supplier we know now uses another bank account number. The Stellar address does not change."""
        old = self.store.one("SELECT * FROM suppliers WHERE id=?", account)
        target = self.store.one("SELECT * FROM suppliers WHERE id=?", supplier_id)
        if not old or not target or account == supplier_id or old["state"] == "linked":
            raise Problem("Only an account without a linked address can be added to another supplier.")
        with self.store.change() as db:
            db.execute("UPDATE accounts SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("UPDATE lines SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("UPDATE wallets SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("DELETE FROM invites WHERE supplier_id=?", (account,))
            db.execute("DELETE FROM suppliers WHERE id=?", (account,))
            self.store.note(who, f"added account ending {account[-4:]} to supplier {target['name']}")
        self.check_lines()

    def _supplier(self, supplier_id):
        row = self.store.one("SELECT * FROM suppliers WHERE id=?", supplier_id)
        if not row:
            raise Problem("There is no such supplier.")
        return row

    def invite(self, user, supplier_id):
        """Make a private link. It ends the supplier's earlier one."""
        supplier = self._supplier(supplier_id)
        if user["role"] != "approver" or not user["address"]:
            raise Problem("An approver with an approval key must make the link.")
        token = secrets.token_urlsafe(32)
        with self.store.change():
            self.store.run("DELETE FROM invites WHERE supplier_id=?", supplier_id)
            self.store.run(
                "INSERT INTO invites(token, supplier_id, approver, expires) VALUES(?,?,?,?)",
                _hash(token),
                supplier_id,
                user["address"],
                int(time.time()) + INVITE_DAYS * DAY,
            )
            self.store.run("UPDATE suppliers SET state='invited' WHERE id=? AND state='new'", supplier_id)
            self.store.note(user["name"], f"made a supplier link for {supplier['name']}")
        return token

    def invited(self, token):
        """(invite, supplier) for a link that is still good: one supplier, one new wallet, one confirmation."""
        row = self.store.one("SELECT * FROM invites WHERE token=? AND expires>?", _hash(token), int(time.time()))
        if row and row["used"]:
            raise Problem(
                "This link has been used. If you made a wallet with it, open the wallet page without the link."
            )
        if not row:
            raise Problem("This link is no longer valid. Ask the company for a new one.")
        return row, self._supplier(row["supplier_id"])

    def supplier_next(self, token, address):
        """What the supplier must sign next: first accept the token if needed, then the link or the change."""
        invite, supplier = self.invited(token)
        address = rules.stellar_address(address)
        if not address:
            raise Problem("This is not a Stellar address. It starts with G or C.")
        payee = bytes.fromhex(supplier["payee_hash"])
        if self._ledger(self.ledger.needs_token, address):
            operation = self._ledger(self.ledger.draft, "accept_token", [address], address=address)
            return self._ask("accept_token", supplier["id"], operation, address)
        current = self._ledger(self.ledger.payee, payee)
        if not current:
            operation = self._ledger(
                self.ledger.draft, "link", [address, invite["approver"]], payee=payee, address=address
            )
            return self._ask("link", supplier["id"], operation, address)
        if current == address:
            raise Problem("This address is already linked.")
        self.store.run("UPDATE suppliers SET new_address=? WHERE id=?", address, supplier["id"])
        operation = self._ledger(self.ledger.draft, "request_change", [current], payee=payee, new=address)
        return self._ask("request_change", supplier["id"], operation, current) | {"change": True}

    def supplier_signed(self, token, signing_id, address, signature):
        """Returns ('next' when another signature is needed, else 'done', transaction if one was sent)."""
        _, supplier = self.invited(token)
        asked = self.store.one("SELECT * FROM signings WHERE id=? AND subject=?", signing_id, supplier["id"])
        if not asked:
            raise Problem("This request is too old. Start again.")
        row, operation = self._signed(signing_id, address, signature)
        if row["purpose"] == "accept_token":
            return "next", self._send_and_wait(operation)
        with self.store.change():
            if row["purpose"] == "link":  # keep it until the approver has compared the address and signed as well
                self.store.run("DELETE FROM signings WHERE purpose='supplier-signed' AND subject=?", supplier["id"])
                self.store.run(
                    "INSERT INTO signings VALUES(?,?,?,?,?)",
                    secrets.token_urlsafe(18),
                    "supplier-signed",
                    supplier["id"],
                    json.dumps(operation),
                    int(time.time()) + INVITE_DAYS * DAY,
                )
                self.store.run("UPDATE suppliers SET address=?, state='signed' WHERE id=?", address, supplier["id"])
        tx = ""
        if row["purpose"] == "request_change":
            tx = self._send_and_wait(operation)
            self.store.run("UPDATE suppliers SET new_address=NULL WHERE id=?", supplier["id"])
        self._use_invite(token, supplier, "signed with the supplier's own wallet")
        return "done", tx

    def supplier_lost_wallet(self, token):
        """The supplier cannot sign with the old address. Two approvers must then agree to the new one."""
        invite, supplier = self.invited(token)
        if invite["passkey"]:  # the new address is the wallet that this link made
            self.store.run(
                "UPDATE suppliers SET new_address=(SELECT address FROM wallets WHERE passkey=?) WHERE id=?",
                invite["passkey"],
                supplier["id"],
            )
            supplier = self._supplier(supplier["id"])
        if not supplier["new_address"]:
            raise Problem("Choose the new address first.")
        self._use_invite(token, supplier, "asked for a new address without the old wallet")

    def _use_invite(self, token, supplier, what):
        self.store.run("UPDATE invites SET used=1 WHERE token=?", _hash(token))
        self.store.note(f"supplier {supplier['name']}", what)

    def finish_changes(self):
        """Apply changes of addresses and approvers whose waiting time is over."""
        for supplier in self.store.all("SELECT * FROM suppliers WHERE state='linked'"):
            payee = bytes.fromhex(supplier["payee_hash"])
            change = self.ledger.change(payee)
            if change and change.ready_at and change.ready_at <= time.time():
                with self.sending:
                    self._send_and_wait(prepared=self.ledger.prepare_apply_change(payee))
                self.store.run("UPDATE suppliers SET address=? WHERE id=?", self.ledger.payee(payee), supplier["id"])
                self.store.note("server", f"used the new address of {supplier['name']} after the waiting time")

        for remove, add, change in self.approver_changes():
            if not add and change.ready_at and change.ready_at <= time.time():  # with a new person, that person signs
                self._send_and_wait(prepared=self.ledger.prepare_remove_approver(remove))
                self._after_approver_change("approver_apply", f"{remove}>")
                self.store.note("server", f"removed approver {remove} after the waiting time")
