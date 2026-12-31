"""Signing: drafted on the server, signed in the person's browser, sent from the server."""

from __future__ import annotations

import base64
import json
import re
import secrets
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from . import rules
from .core import Part, Problem, ask_ledger

if TYPE_CHECKING:
    from sqlite3 import Row

    from .batches import Batches
    from .core import Shared
    from .judging import Judging
    from .orders import Orders
    from .paying import Paying
    from .people import People
    from .releasing import Releasing
    from .sending import Sending
    from .suppliers import Suppliers

SIGNING_SECONDS = 15 * 60
SAID = {
    "approve": "approved payment list",
    "cancel": "cancelled payment list",
    "vouch": "confirmed the order from supplier",
    "repeat": "let a bill be paid again, line",
    "early": "paid a bill before its day for what the supplier offered, line",
    "allow": "agreed how much of our money may be locked for the bills of supplier",
    "pause": "stopped all payments",
    "resume": "agreed to start payments again",
    "approver_apply": "agreed to the new people",
    "approver_request": "asked to change the people",
    "approver_cancel": "cancelled the change of people",
    "cancel_change": "kept the old wallet of supplier",
}
OWN_PAGE_IS_ENOUGH = ("vouch", "approver_apply")  # what a colleague without a wallet may sign
LINKED = (
    "You ordered from a supplier in this list, so another approver must sign too."  # else one could pay an own wallet
)


class Requests(Part):
    """What somebody was asked to sign. Each request is taken once."""

    def make(self, purpose: str, subject: int | str, operation: dict, address: str) -> dict:
        payload = ask_ledger(self.ledger.payload, operation, address)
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

    def take(self, signing_id: str, signatures: dict[str, bytes]) -> tuple[Row, dict]:
        """Take the signing request once, with the signatures checked and added: {address: signature}."""
        row = self.store.one("SELECT * FROM signings WHERE id=?", signing_id)
        if not row or row["expires"] < time.time():
            raise Problem("This request is too old. Start again.")
        operation = json.loads(row["operation"])
        for address, signature in signatures.items():
            operation = ask_ledger(self.ledger.add_signature, operation, address, signature)
        self.store.run("DELETE FROM signings WHERE id=?", signing_id)
        return row, operation


class Signing(Part):
    def __init__(
        self,
        shared: Shared,
        requests: Requests,
        sending: Sending,
        people: People,
        suppliers: Suppliers,
        orders: Orders,
        judging: Judging,
        releasing: Releasing,
        batches: Batches,
        paying: Paying,
    ) -> None:
        super().__init__(shared)
        self.requests, self.sending, self.people, self.suppliers = requests, sending, people, suppliers
        self.orders, self.judging, self.releasing = orders, judging, releasing
        self.batches, self.paying = batches, paying
        self.pay_soon: Callable = paying.pay  # the running server replaces this with its background worker

    def begin(self, user: Row, purpose: str, subject: str = "") -> dict:
        """Prepare something for this person to sign. Returns what the browser needs."""
        address = user["address"] or user["page"]
        if not user["page"] or (purpose not in OWN_PAGE_IS_ENOUGH and not user["address"]):
            raise Problem("Only an approver with a wallet can sign this.")
        operation = ask_ledger(self._draft_for, purpose, subject, user)
        notice = (
            LINKED if purpose == "approve" and address in json.loads(self.batches.get(int(subject))["linkers"]) else ""
        )
        asked = self.requests.make(purpose, subject, operation, address)
        page = ask_ledger(self.ledger.payload, operation, user["page"])
        return asked | {
            "page_payload": base64.b64encode(page).decode(),
            "check": self._check_material(purpose, subject),
            "notice": notice,
        }

    def _check_material(self, purpose: str, subject: str) -> dict:
        """What an approver's browser needs to work out every code in the request itself (pages/check.js).
        It holds the company secret, so it goes only to a signed-in approver, never to a supplier or into a page."""
        material = {"company": {"id": self.company.id, "salt": self.company.salt.hex()}}
        if purpose in ("approve", "cancel"):
            frozen = self.batches.lines(int(subject))
            lines = {
                row["id"]: row
                for row in self.store.all(
                    "SELECT l.* FROM lines l JOIN batch_lines b ON b.line_id=l.id WHERE b.batch_id=?", int(subject)
                )
            }
            return material | {
                "lines": [self._shown(lines[i], p.seq, p.cents, p.address) | {"due": p.due} for i, p in frozen.items()]
            }
        if purpose == "early":
            line = self.batches.approved_line(int(subject))
            approved = self.batches.lines(line["batch_id"])[line["id"]]
            return material | {"lines": [self._shown(line, 1, approved.cents, approved.address)]}
        if purpose == "repeat":
            line = self.releasing.held(int(subject), "repeat")
            return material | {
                "lines": [
                    self._shown(line, line["seq"], line["cents"], self.suppliers.get(line["supplier_id"])["address"])
                ]
            }
        if purpose in ("vouch", "cancel_change", "allow"):
            about = self._vouch_for(subject)[1] if purpose == "vouch" else subject.split("|")[0]
            supplier = self.suppliers.get(about)
            return material | {"supplier": {"account": supplier["id"], "name": self._one_line(supplier["name"])}}
        if purpose.startswith("approver_"):
            return material | {
                "people": {
                    u["address"] or u["page"]: u["name"]
                    for u in self.people.colleagues()
                    if (u["address"] or u["page"]) in subject
                }
            }
        return material

    @staticmethod
    def _vouch_for(subject: str) -> tuple[int, str, str]:
        """(order, account, public half of the code) in "order|account|code"."""
        order, account, code = subject.split("|")
        if not re.fullmatch("[0-9a-f]{64}", code):
            raise Problem("This request is not readable.")
        return int(order), account, code

    def _shown(self, line: Row, seq: int, cents: int, address: str) -> dict:
        supplier = self.suppliers.get(line["supplier_id"])
        invoices = rules.invoices_of(line["reference"], line["shape"])
        order = self.orders.of_account(supplier["id"])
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
    def _one_line(text: str) -> str:
        return " ".join((text or "").split())

    def _draft_for(self, purpose: str, subject: str, user: Row) -> dict:
        address = user["address"] or user["page"]
        signers = list(dict.fromkeys((user["page"], address)))
        if purpose == "vouch":
            order_id, account, code = self._vouch_for(subject)
            self.orders.new_supplier(user, order_id, account)
            payee = bytes.fromhex(self.suppliers.get(account)["payee_hash"])
            return self.ledger.draft("vouch", signers, payee=payee, code=code)
        if purpose == "approver_apply":
            change = self.people.named_in(subject)
            if change["add"] != address or change["page"] != user["page"]:
                raise Problem("The new person must sign this.")
            return self.ledger.draft(purpose, signers, **change)
        if purpose == "approve":
            batch = self.batches.read(int(subject))
            if batch["state"] != "waiting":
                raise Problem("These payments need no approval now.")
            first = not self.store.one("SELECT 1 FROM approvals WHERE batch_id=?", batch["id"])
            if first and self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND repeat_by=?", batch["id"], address):
                raise Problem(
                    "You released a repeated payment in this list, so another approver must approve it first."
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
            return self.ledger.draft("cancel", signers, root=bytes.fromhex(self.batches.get(int(subject))["root"]))
        if purpose == "repeat":
            line = self.releasing.held(int(subject), "repeat")
            supplier = self.store.one("SELECT * FROM suppliers WHERE id=?", line["supplier_id"])
            return self.ledger.draft(
                "repeat",
                signers,
                key=bytes.fromhex(line["key"]),
                seq=line["seq"],
                cents=line["cents"],
                payee=bytes.fromhex(supplier["payee_hash"]),
            )
        if purpose == "early":
            return self.batches.draft_bill("early", signers, int(subject), cents=self.batches.offered(int(subject)))
        if purpose in ("pause", "resume"):
            return self.ledger.draft(purpose, signers)
        if purpose == "allow":
            account, cents = subject.split("|")
            payee = bytes.fromhex(self.suppliers.get(account)["payee_hash"])
            return self.ledger.draft("allow", signers, payee=payee, cents=int(cents))
        if purpose.startswith("approver_"):
            return self.ledger.draft(purpose, signers, **self.people.named_in(subject))
        if purpose == "cancel_change":
            return self.ledger.draft(
                "cancel_change", signers, payee=bytes.fromhex(self.suppliers.get(subject)["payee_hash"])
            )
        raise Problem("Unknown request.")

    def finish(self, user: Row, signing_id: str, signature: bytes, page_signature: bytes) -> str:
        """Send what the person signed, then bring our records up to date from the ledger."""
        signatures = {user["address"] or user["page"]: signature, user["page"]: page_signature}
        row, operation = self.requests.take(signing_id, signatures)
        purpose, subject = row["purpose"], row["subject"]
        if purpose == "approve":
            tx = self.paying.send_approval(operation, int(subject))
        elif purpose == "early":
            tx = self.paying.send_early(operation, int(subject))
        else:
            tx = self.sending.send_and_wait(operation)
        about = subject.split("|")[0]
        if purpose in ("vouch", "cancel_change"):
            about = self.suppliers.get(subject.split("|")[purpose == "vouch"])["name"]
        if purpose == "allow":
            about = f"{self.suppliers.get(about)['name']}: {rules.money(int(subject.split('|')[1]))}"
        self.store.note(user["name"], f"{SAID.get(purpose, purpose)} {about}, transaction {tx[:12]}")
        if purpose == "approve":
            self.store.run(
                "INSERT OR IGNORE INTO approvals VALUES(?,?,?,?)", int(subject), user["address"], user["name"], tx
            )
            self.store.run(
                "UPDATE approvals SET tx=? WHERE batch_id=? AND address=?", tx, int(subject), user["address"]
            )
            if self.batches.read(int(subject))["state"] == "approved":
                self.pay_soon(int(subject))
        elif purpose == "cancel":
            self.batches.read(int(subject))
        elif purpose == "allow":
            supplier, cents = subject.split("|")
            waits = ask_ledger(self.ledger.aside_of, bytes.fromhex(self.suppliers.get(supplier)["payee_hash"]))[
                1
            ] != int(cents)
            self.store.put(f"asked to allow {supplier}", {"cents": int(cents), "who": user["name"]} if waits else None)
        elif purpose == "repeat":
            self.store.run("UPDATE lines SET repeat_by=? WHERE id=?", user["address"], int(subject))
        elif purpose.startswith("approver_"):
            self.people.after_change(purpose, subject)
        self.judging.check_lines()
        return tx
