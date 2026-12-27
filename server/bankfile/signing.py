"""Signing: drafted on the server, signed in the person's browser, sent from the server."""

import base64
import json
import re
import secrets
import time

from . import rules
from .core import Problem

SIGNING_SECONDS = 15 * 60
OWN_PAGE_IS_ENOUGH = ("vouch", "approver_apply")  # what a colleague without a wallet may sign
LINKED = (
    "You ordered from a supplier in this batch, so another approver must sign too."  # else one could pay an own wallet
)


class Signing:
    def begin(self, user, purpose, subject=""):
        """Prepare something for this person to sign. Returns what the browser needs."""
        address = user["address"] or user["page"]
        if not user["page"] or (purpose not in OWN_PAGE_IS_ENOUGH and not user["address"]):
            raise Problem("Only an approver with a wallet can sign this.")
        operation = self._ledger(self._draft_for, purpose, subject, user)
        notice = LINKED if purpose == "approve" and address in json.loads(self._batch(int(subject))["linkers"]) else ""
        asked = self._ask(purpose, subject, operation, address)
        page = self._ledger(self.ledger.payload, operation, user["page"])
        return asked | {
            "page_payload": base64.b64encode(page).decode(),
            "check": self._check_material(purpose, subject),
            "notice": notice,
        }

    def _check_material(self, purpose, subject):
        """What an approver's browser needs to work out every code in the request itself (web/public/check.js).
        It holds the company secret, so it goes only to a signed-in approver, never to a supplier or into a page."""
        material = {"company": {"id": self.company.id, "salt": self.company.salt.hex()}}
        if purpose in ("approve", "cancel"):
            frozen = self._batch_lines(int(subject))
            lines = {
                row["id"]: row
                for row in self.store.all(
                    "SELECT l.* FROM lines l JOIN batch_lines b ON b.line_id=l.id WHERE b.batch_id=?", int(subject)
                )
            }
            return material | {"lines": [self._shown(lines[i], p.seq, p.cents, p.address) for i, p in frozen.items()]}
        if purpose == "repeat":
            line = self._held(int(subject), "repeat")
            return material | {
                "lines": [self._shown(line, line["seq"], line["cents"], self._supplier(line["supplier_id"])["address"])]
            }
        if purpose in ("vouch", "cancel_change"):
            supplier = self._supplier(self._vouch_for(subject)[1] if purpose == "vouch" else subject)
            return material | {"supplier": {"account": supplier["id"], "name": self._one_line(supplier["name"])}}
        if purpose.startswith("approver_"):
            return material | {
                "people": {
                    u["address"] or u["page"]: u["name"]
                    for u in self.colleagues()
                    if (u["address"] or u["page"]) in subject
                }
            }
        return material

    @staticmethod
    def _people_in(subject):
        """The addresses in "to remove>to add>page key of who is added". One of the first two may be empty."""
        remove, add, page = subject.split(">")
        return {"remove": remove, "add": add, "page": page}

    @staticmethod
    def _vouch_for(subject):
        """(order, account, public half of the code) in "order|account|code"."""
        order, account, code = subject.split("|")
        if not re.fullmatch("[0-9a-f]{64}", code):
            raise Problem("This request is not readable.")
        return int(order), account, code

    def _shown(self, line, seq, cents, address):
        supplier = self._supplier(line["supplier_id"])
        invoices = rules.invoices_of(line["reference"], line["shape"])
        order = self.order_of(supplier["id"])
        return {
            "account": supplier["id"],
            "name": self._one_line(supplier["name"]),
            "order": order and {k: order[k] for k in ("who", "supplier", "cents", "contact")},
            "invoices": [self._one_line(i) for i in invoices],
            "seq": seq,
            "cents": cents,
            "address": address or "",
        }

    @staticmethod
    def _one_line(text):
        return " ".join((text or "").split())

    def _draft_for(self, purpose, subject, user):
        address = user["address"] or user["page"]
        signers = list(dict.fromkeys((user["page"], address)))
        if purpose == "vouch":
            order_id, account, code = self._vouch_for(subject)
            self._order_for(user, order_id, account)
            payee = bytes.fromhex(self._supplier(account)["payee_hash"])
            return self.ledger.draft("vouch", signers, payee=payee, code=code)
        if purpose == "approver_apply":
            change = self._people_in(subject)
            if change["add"] != address or change["page"] != user["page"]:
                raise Problem("The new person must sign this.")
            return self.ledger.draft(purpose, signers, **change)
        if purpose == "approve":
            batch = self.read_batch(int(subject))
            if batch["state"] != "waiting":
                raise Problem("This batch does not need an approval now.")
            first = not self.store.one("SELECT 1 FROM approvals WHERE batch_id=?", batch["id"])
            if first and self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND repeat_by=?", batch["id"], address):
                raise Problem(
                    "You released a repeated payment in this batch, so another approver must approve it first."
                )
            return self.ledger.draft(
                "approve",
                signers,
                root=bytes.fromhex(batch["root"]),
                total=batch["total"],
                count=batch["count"],
                expires=batch["expires"],
            )
        if purpose == "cancel":
            return self.ledger.draft("cancel", signers, root=bytes.fromhex(self._batch(int(subject))["root"]))
        if purpose == "repeat":
            line = self._held(int(subject), "repeat")
            supplier = self.store.one("SELECT * FROM suppliers WHERE id=?", line["supplier_id"])
            return self.ledger.draft(
                "repeat",
                signers,
                key=bytes.fromhex(line["key"]),
                seq=line["seq"],
                cents=line["cents"],
                payee=bytes.fromhex(supplier["payee_hash"]),
            )
        if purpose in ("pause", "resume"):
            return self.ledger.draft(purpose, signers)
        if purpose.startswith("approver_"):
            return self.ledger.draft(purpose, signers, **self._people_in(subject))
        if purpose == "cancel_change":
            return self.ledger.draft(
                "cancel_change", signers, payee=bytes.fromhex(self._supplier(subject)["payee_hash"])
            )
        raise Problem("Unknown request.")

    def _ask(self, purpose, subject, operation, address):
        payload = self._ledger(self.ledger.payload, operation, address)
        signing_id = secrets.token_urlsafe(18)
        with self.store.change():
            self.store.run("DELETE FROM signings WHERE expires<?", int(time.time()))
            self.store.run(
                "INSERT INTO signings VALUES(?,?,?,?,?)",
                signing_id,
                purpose,
                str(subject),
                json.dumps(operation),
                int(time.time()) + SIGNING_SECONDS,
            )
        return {
            "id": signing_id,
            "address": address,
            "payload": base64.b64encode(payload).decode(),
            "entry": self.ledger.unsigned_entry(operation, address) if address.startswith("C") else "",
            "transaction": operation.get("envelope", ""),  # to accept the token: wallets sign it as a whole
            "until": operation.get("until"),
            "practice": self.ledger.practice,
            "purpose": purpose,
        }

    def _signed(self, signing_id, signatures):
        """Take the signing request once, with the signatures checked and added: {address: signature}."""
        row = self.store.one("SELECT * FROM signings WHERE id=?", signing_id)
        if not row or row["expires"] < time.time():
            raise Problem("This request is too old. Start again.")
        operation = json.loads(row["operation"])
        for address, signature in signatures.items():
            operation = self._ledger(self.ledger.add_signature, operation, address, signature)
        self.store.run("DELETE FROM signings WHERE id=?", signing_id)
        return row, operation

    def finish(self, user, signing_id, signature, page_signature):
        """Send what the person signed, then bring our records up to date from the ledger."""
        signatures = {user["address"] or user["page"]: signature, user["page"]: page_signature}
        row, operation = self._signed(signing_id, signatures)
        purpose, subject = row["purpose"], row["subject"]
        tx = self.send_approval(operation, int(subject)) if purpose == "approve" else self._send_and_wait(operation)
        self.store.note(user["name"], f"signed: {purpose} {subject.split('|')[0]} ({tx[:12]})")
        if purpose == "approve":
            self.store.run(
                "INSERT OR IGNORE INTO approvals VALUES(?,?,?,?)", int(subject), user["address"], user["name"], tx
            )
            self.store.run(
                "UPDATE approvals SET tx=? WHERE batch_id=? AND address=?", tx, int(subject), user["address"]
            )
            if self.read_batch(int(subject))["state"] == "approved":
                self.pay_soon(int(subject))
        elif purpose == "cancel":
            self.read_batch(int(subject))
        elif purpose == "repeat":
            self.store.run("UPDATE lines SET repeat_by=? WHERE id=?", user["address"], int(subject))
        elif purpose.startswith("approver_"):
            self._after_approver_change(purpose, subject)
        self.check_lines()
        return tx

    def _send_and_wait(self, operation=None, prepared=None, what="", wallet=""):
        """`what` and `wallet` say in our records what the network fee was for."""
        with self.sending:
            prepared = prepared or self._ledger(self.ledger.prepare, operation)
            self._ledger(self.ledger.send, prepared)
            end = time.time() + self.wait_seconds
            while (result := self._ledger(self.ledger.outcome, prepared)) == "unknown" and time.time() < end:
                time.sleep(1)
        if result != "done":
            raise Problem("The ledger did not confirm this. Look again in a minute before you repeat it.")
        self.note_fee(what or (operation or {}).get("action", ""), prepared.tx, wallet)
        return prepared.tx

    # ---- Replacing approvers: two agree, a wait, then the new one signs ----

    def _after_approver_change(self, purpose, subject):
        change = tuple(self._people_in(subject).values())
        if purpose == "approver_request":
            self.store.run("INSERT OR IGNORE INTO approver_changes VALUES(?,?,?)", *change)
        else:
            self.store.run("DELETE FROM approver_changes WHERE remove=? AND added=? AND page=?", *change)
        for batch in self.store.all("SELECT id FROM batches WHERE state IN ('waiting','approved')"):
            self.read_batch(batch["id"])

    def approver_changes(self):
        """[(address to remove, address to add, its page key, what the ledger says)] of every change that waits."""
        rows = [tuple(r) for r in self.store.all("SELECT * FROM approver_changes")]
        found = [(*change, self._ledger(self.ledger.approver_change, *change)) for change in rows]
        return [f for f in found if f[3]]
