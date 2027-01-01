"""Ore Ltd in the demo: a company of the chain that has a contract of its own, with its own approvers and supplier.

The demo plays its people here. Everything that its contract does, they signed for."""

from __future__ import annotations

import json
import secrets
from typing import TYPE_CHECKING, Any

from stellar_sdk import Keypair, scval

from ..core import DAY
from ..ledger import PayLine, signed_digest
from ..ledger.soroban import SorobanLedger

if TYPE_CHECKING:
    from .cheats import DemoLedger

LIMIT = 1000_00  # one approver of Ore Ltd may pay this much alone


class NextCompany:
    def __init__(self, payer: DemoLedger) -> None:
        folder = payer.file.parent / "next-company"
        folder.mkdir(exist_ok=True)
        payer._key("sender")  # its fee account pays for both, so the keys must exist
        (folder / "server-keys.json").write_bytes(payer.key_file.read_bytes())
        (folder / "stellar.json").write_text(json.dumps({k: payer.state[k] for k in ("wasm_hash", "token", "asset")}))
        self.payer = payer
        self.ledger = SorobanLedger(folder, payer.wasm, payer.change_wait, payer.window, payer.wanted, opening=0)
        self.wallets = {name: Keypair.random() for name in ("vouches", "approves")}
        self.pages = {name: Keypair.random() for name in self.wallets}

    def open(self) -> str:
        """Returns the address of its contract."""
        people = {self.wallets[name].public_key: self.pages[name].public_key for name in self.wallets}
        self.ledger.open_account(people, LIMIT)
        return self.ledger.address

    def _signed(self, name: str, action: str, **what: Any) -> str:
        wallet, page = self.wallets[name], self.pages[name]
        operation = self.ledger.draft(action, [page.public_key, wallet.public_key], **what)
        for key in (page, wallet):
            said = key.sign(signed_digest(self.ledger.payload(operation, key.public_key)))
            operation = self.ledger.add_signature(operation, key.public_key, said)
        return self.ledger._confirmed(self.ledger.prepare(operation)).tx

    def ask(self, supplier: str) -> dict:
        """Lets its supplier in. Returns what that supplier has to sign."""
        self.payee, code = secrets.token_bytes(32), Keypair.random()
        self._signed("vouches", "vouch", payee=self.payee, code=code.raw_public_key().hex())
        said = scval.to_address(self.ledger.address).to_xdr_bytes() + self.payee
        said = code.sign(said + scval.to_address(supplier).to_xdr_bytes())
        return self.ledger.draft("link", [supplier], payee=self.payee, address=supplier, code=said)

    def linked(self, operation: dict, supplier: str, signature: bytes) -> str:
        operation = self.ledger.add_signature(operation, supplier, signature)
        return self.ledger._confirmed(self.ledger.prepare(operation)).tx

    def approve(self, supplier: str, cents: int, due: int) -> dict:
        """Approves its supplier's bill. Returns what it tells the company that pays it: which bill follows."""
        line = PayLine((secrets.token_bytes(32),), 1, self.payee, cents, supplier, due)
        _, lines = self.ledger._pay_arguments(self.ledger.batch_root([line]), [line], [line])
        self.bill, self.root = line, self.ledger.batch_root([line])
        tx = self._signed("approves", "approve", root=self.root, total=cents, count=1, expires=due + 7 * DAY)
        return {"batch": self.root.hex(), "lines": lines.to_xdr(), "tx": tx}

    def cancel(self) -> str:
        return self._signed("vouches", "cancel", root=self.root)

    def paid_in(self) -> str:
        """The transaction that paid its supplier, "" while there is none."""
        return self.ledger.find_payment(self.payee, self.bill.keys[0], 1) or ""
