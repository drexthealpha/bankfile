"""Trying to cheat: a server gone bad skips its own checks and asks the contract directly."""

from __future__ import annotations

import base64
import json
import os
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from flask import abort, request
from stellar_sdk import Keypair

from ..core import Problem, ask_ledger
from ..ledger import PayLine

if TYPE_CHECKING:
    from ..service import Service

SUPPLIER = "6200000000000000123"  # Steel Ltd in both sample files


def tricks(service: Service, person: Callable[[str], Any]) -> dict[str, Callable[[], dict]]:
    """Each attempt by its name in the address."""
    store = service.store
    ledger: Any = service.ledger  # with the tricks of cheats.py, or the practice ledger's
    passed: dict[str, Any] = {}  # the bill that is passed on, and what was asked to be signed last

    def _first_payment() -> tuple[bytes, PayLine, list[PayLine], str]:
        sent = store.one("SELECT * FROM sends WHERE state='done' ORDER BY id LIMIT 1") or abort(400)
        frozen = service.batches.lines(sent["batch_id"])
        root = bytes.fromhex(store.one("SELECT root FROM batches WHERE id=?", sent["batch_id"])["root"])
        return root, frozen[json.loads(sent["line_ids"])[0]], list(frozen.values()), sent["body"]

    def _in_words(refusal: Any) -> dict:
        return {"code": refusal.code, "name": refusal.name, "text": str(refusal)}

    def _refused(call: Callable, *args: Any) -> dict:
        with service.shared.one_at_a_time:
            refusal, tx = ask_ledger(call, *args)
        return {"refusal": _in_words(refusal), "tx": ledger.explorer(tx)}

    def change_amount() -> dict:
        root, line, batch_lines, sent = _first_payment()
        return _refused(ledger.try_pay, root, line, batch_lines, sent, line.cents * 10)

    def pass_on_twice() -> dict:
        """Ben approves 100.00 alone. Steel Ltd pays one company with all of that bill, and then somebody else."""
        said = request.get_json()
        for address, signature in said.get("signed", {}).items():
            passed["asked"] = ask_ledger(ledger.add_signature, passed["asked"], address, base64.b64decode(signature))
        if passed and "signed" in said:
            service.sending.send_and_wait(passed["asked"])
            (root, line, lines), to = passed["bill"], str(said["to"])
            if passed["asked"]["action"] == "assign":
                return _refused(ledger.try_pass_on, *passed["bill"])
            asked = ask_ledger(
                ledger.draft_bill, "assign", [line.address], root, line, lines, address=to, cents=line.cents
            )
        else:
            ben, payee = person("ben"), bytes.fromhex(service.suppliers.get(SUPPLIER)["payee_hash"])
            line = PayLine((os.urandom(32),), 1, payee, 10_000, ask_ledger(ledger.payee, payee))
            passed["bill"] = root, _, _ = ledger.batch_root([line]), line, [line]
            sealed = {"root": root, "total": line.cents, "count": 1, "expires": int(time.time()) + 3600}
            asked = ask_ledger(ledger.draft, "approve", [ben["page"], ben["address"]], **sealed)
        passed["asked"] = asked
        return {"sign": {who: base64.b64encode(ledger.payload(asked, who)).decode() for who in asked["signers"]}}

    def other_page() -> dict:
        """Carla's wallet signs on a thief's page, which has a key of its own."""
        said, carla = request.get_json(), person("carla")
        wallet, page = (base64.b64decode(said[k]) for k in ("signature", "page_signature"))
        operation = service.signing.requests.take(said["id"], {carla["address"]: wallet})[1]
        try:
            ask_ledger(ledger.add_signature, operation, carla["page"], page)
        except Problem:
            key, tx = Keypair.from_public_key(said["key"]), ""
            if not ledger.practice:
                with service.shared.one_at_a_time:
                    tx = ask_ledger(ledger.try_other_page, operation, carla["page"], key, page)
            text = "Carla's own wallet signed, but the key of the company's page did not. So her signature is worth nothing"
            return {"refusal": {"text": text}, "tx": ledger.explorer(tx)}
        raise Problem("The contract did not refuse.")

    def approve_twice() -> dict:
        try:
            service.signing.begin(person("ben"), "approve", str(int(request.get_json()["batch"])))
        except Problem as problem:
            return {"refusal": _in_words(problem.__cause__), "tx": ""}
        raise Problem("The contract did not refuse.")

    return {
        "pay-again": lambda: _refused(ledger.try_pay, *_first_payment()),
        "change-amount": change_amount,
        "let-in": lambda: _refused(ledger.try_let_in, bytes.fromhex(service.suppliers.get(SUPPLIER)["payee_hash"])),
        "pass-on-twice": pass_on_twice,
        "pass-on": lambda: _refused(ledger.try_pass_on, *_first_payment()[:3]),
        "other-page": other_page,
        "approve-twice": approve_twice,
    }
