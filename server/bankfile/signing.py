"""Signing: drafted on the server, signed in the person's browser, sent from the server."""

import base64
import json
import secrets
import time

from . import rules
from .core import Problem

SIGNING_SECONDS = 15 * 60
LINKED = (
    "You linked a supplier in this batch, so another approver must sign too."  # else one person could pay an own wallet
)


class Signing:
    def begin(self, user, purpose, subject=""):
        """Prepare something for this person to sign. Returns what the browser needs."""
        address = user["address"]
        if user["role"] != "approver" or not address:
            raise Problem("Only an approver with an approval key can sign.")
        operation = self._ledger(self._draft_for, purpose, subject, address)
        notice = LINKED if purpose == "approve" and address in json.loads(self._batch(int(subject))["linkers"]) else ""
        return self._ask(purpose, subject, operation, address) | {
            "check": self._check_material(purpose, subject),
            "notice": notice,
        }

    def _check_material(self, purpose, subject):
        """What an approver's browser needs to work out every code in the request itself (static/check.js).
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
        if purpose in ("link", "request_change", "cancel_change"):
            supplier = self._supplier(subject)
            return material | {"supplier": {"account": supplier["id"], "name": self._one_line(supplier["name"])}}
        if purpose.startswith("approver_"):
            return material | {"people": {u["address"]: u["name"] for u in self.approvers() if u["address"] in subject}}
        return material

    @staticmethod
    def _people_in(subject):
        """The addresses in "address to remove>address to add". One of them may be empty."""
        remove, _, add = subject.partition(">")
        return remove, add

    def _shown(self, line, seq, cents, address):
        supplier = self._supplier(line["supplier_id"])
        invoices = rules.invoices_of(line["reference"], line["shape"])
        return {
            "account": supplier["id"],
            "name": self._one_line(supplier["name"]),
            "invoices": [self._one_line(i) for i in invoices],
            "seq": seq,
            "cents": cents,
            "address": address or "",
        }

    @staticmethod
    def _one_line(text):
        return " ".join((text or "").split())

    def _draft_for(self, purpose, subject, address):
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
                [address],
                root=bytes.fromhex(batch["root"]),
                total=batch["total"],
                count=batch["count"],
                expires=batch["expires"],
            )
        if purpose == "cancel":
            return self.ledger.draft("cancel", [address], root=bytes.fromhex(self._batch(int(subject))["root"]))
        if purpose == "repeat":
            line = self._held(int(subject), "repeat")
            supplier = self.store.one("SELECT * FROM suppliers WHERE id=?", line["supplier_id"])
            return self.ledger.draft(
                "repeat",
                [address],
                key=bytes.fromhex(line["key"]),
                seq=line["seq"],
                cents=line["cents"],
                payee=bytes.fromhex(supplier["payee_hash"]),
            )
        if purpose in ("pause", "resume"):
            return self.ledger.draft(purpose, [address])
        if purpose.startswith("approver_"):
            remove, add = self._people_in(subject)
            if purpose == "approver_apply" and address != add:
                raise Problem("The new approver must sign this.")
            return self.ledger.draft(purpose, [address], remove=remove, add=add)
        supplier = self._supplier(subject)
        payee = bytes.fromhex(supplier["payee_hash"])
        if purpose == "link":
            row = self.store.one("SELECT * FROM signings WHERE purpose='supplier-signed' AND subject=?", subject)
            if not row or row["expires"] < time.time():
                raise Problem("The supplier has not signed yet, or the signature is too old. Send a new link.")
            operation = json.loads(row["operation"])
            if address not in operation["signers"]:
                raise Problem(
                    "The supplier signed for another approver. That approver must confirm, or send a new link."
                )
            return operation
        if purpose == "request_change":
            if not supplier["new_address"]:
                raise Problem("The supplier has not given a new address.")
            return self.ledger.draft("request_change", [address], payee=payee, new=supplier["new_address"])
        if purpose == "cancel_change":
            return self.ledger.draft("cancel_change", [address], payee=payee)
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
            "until": operation.get("until"),
            "practice": self.ledger.practice,
            "purpose": purpose,
        }

    def _signed(self, signing_id, address, signature):
        """Take the signing request once, with the signature checked and added."""
        row = self.store.one("SELECT * FROM signings WHERE id=? AND purpose<>'supplier-signed'", signing_id)
        if not row or row["expires"] < time.time():
            raise Problem("This request is too old. Start again.")
        operation = self._ledger(self.ledger.add_signature, json.loads(row["operation"]), address, signature)
        self.store.run("DELETE FROM signings WHERE id=?", signing_id)
        return row, operation

    def finish(self, user, signing_id, signature):
        """Send what the person signed, then bring our records up to date from the ledger."""
        row, operation = self._signed(signing_id, user["address"], signature)
        purpose, subject = row["purpose"], row["subject"]
        tx = self._send_and_wait(operation)
        self.store.note(
            user["name"], f"signed: {purpose} {subject if purpose != 'link' else '...' + subject[-4:]} ({tx[:12]})"
        )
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
        elif purpose == "link":
            self.store.run("DELETE FROM signings WHERE purpose='supplier-signed' AND subject=?", subject)
            address = self._ledger(self.ledger.payee, bytes.fromhex(self._supplier(subject)["payee_hash"]))
            self.store.run("UPDATE suppliers SET address=?, state='linked' WHERE id=?", address, subject)
        elif purpose.startswith("approver_"):
            self._after_approver_change(purpose, subject)
        elif purpose in ("request_change", "cancel_change"):
            change = self._ledger(self.ledger.change, bytes.fromhex(self._supplier(subject)["payee_hash"]))
            if purpose == "cancel_change" or (change and change.ready_at):
                self.store.run("UPDATE suppliers SET new_address=NULL WHERE id=?", subject)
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
        remove, add = self._people_in(subject)
        if purpose == "approver_request":
            self.store.run("INSERT OR IGNORE INTO approver_changes VALUES(?,?)", remove, add)
        else:
            self.store.run("DELETE FROM approver_changes WHERE remove=? AND added=?", remove, add)
        for batch in self.store.all("SELECT id FROM batches WHERE state IN ('waiting','approved')"):
            self.read_batch(batch["id"])

    def approver_changes(self):
        """[(address to remove, address to add, what the ledger says)] of every change that waits."""
        rows = self.store.all("SELECT * FROM approver_changes")
        found = [
            (r["remove"], r["added"], self._ledger(self.ledger.approver_change, r["remove"], r["added"])) for r in rows
        ]
        return [f for f in found if f[2]]
