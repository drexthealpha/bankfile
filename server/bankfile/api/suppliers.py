"""Orders, suppliers, and the supplier's own page behind a private link."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from flask import abort, g, request

from ..core import Problem, ask_ledger
from ..orders import alike
from . import rows, signature_in

if TYPE_CHECKING:
    from flask import Flask

    from ..service import Service


def add_suppliers(app: Flask, service: Service, needs: Callable, pages: str) -> Any:
    store, ledger = service.store, service.ledger

    @app.get("/api/orders")
    @needs()
    def orders() -> dict:
        """What this person wrote down, and the bills that wait. A bill is shown only to who said before what was
        ordered."""
        mine = rows(store.all("SELECT * FROM orders WHERE who=? ORDER BY id DESC", g.user["name"]))
        unknown = service.orders.unknown_accounts()
        for order in mine:
            order["late"] = [s["id"] for s in unknown if service.orders.written_later(order, s["id"])]
            order["known"] = [s["id"] for s in unknown if service.orders.known(order, s["id"])]
            if order["account"]:  # used already: it still tells whose other account this is, when no newer order does
                newer = {account for one in mine[: mine.index(order)] for account in one["known"]}
                names = {s["id"]: s["name"] for s in unknown if alike(s["name"], order["supplier"])}
                order["known"] = [account for account in order["known"] if account in names.keys() - newer]
            order["asked"] = service.suppliers.is_asked(order["account"])
        return {
            "mine": mine,
            "bills": rows(unknown) if mine else [],
            "waiting": len(unknown),
        }

    @app.post("/api/orders")
    @needs()
    def note_order() -> dict:
        *said, account = (
            str(request.get_json().get(k) or "") for k in ("supplier", "amount", "contact", "signature", "account")
        )
        order = service.orders.note(g.user, *said)
        return {"id": order, "account": service.orders.expect_account(order, account)}

    @app.post("/api/orders/<int:order_id>/link")
    @needs()
    def link(order_id: int) -> dict:
        """After the colleague signed: the private page for the supplier."""
        account = str(request.get_json().get("account", ""))
        vouch = ask_ledger(ledger.vouched, bytes.fromhex(service.suppliers.get(account)["payee_hash"]))
        if not vouch or vouch.by != (g.user["address"] or g.user["page"]):
            raise Problem("Sign first that you ordered from this supplier.")
        token = service.orders.make_link(g.user, order_id, account)
        service.judging.check_lines()
        return {"token": token}

    @app.post("/api/orders/<int:order_id>/same")
    @needs()
    def same(order_id: int) -> dict:
        """One more account of a supplier who is paid already. The money goes where that supplier said."""
        account = str(request.get_json().get("account", ""))
        known = service.orders.known(service.orders.own(g.user, order_id), account)
        if not known:
            raise Problem("Nobody here pays the contact of this order yet.")
        service.supplier_page.attach_account(g.user["name"], account, known)
        store.run("UPDATE orders SET account=? WHERE id=?", known, order_id)
        return {}

    @app.get("/api/suppliers")
    @needs()
    def suppliers() -> dict:
        found = rows(store.all("SELECT id, name, state, address, payee_hash FROM suppliers ORDER BY name, id"))
        for supplier in found:
            payee, order = bytes.fromhex(supplier.pop("payee_hash")), service.orders.of_account(supplier["id"])
            linked = supplier["state"] == "linked" and ledger.is_open()
            change = ask_ledger(ledger.change, payee) if linked else None
            supplier["change"] = change and {"new": change.new, "by": change.by, "ready_at": change.ready_at}
            supplier["order"] = order and {k: order[k] for k in ("id", "who", "supplier", "cents")}
            supplier["accounts"] = [
                a["account"] for a in store.all("SELECT account FROM accounts WHERE supplier_id=?", supplier["id"])
            ]
        return {"rows": found}

    # The supplier's own page. The private link is the permission; there is no sign-in.
    @app.get("/api/supplier/<token>")
    def supplier_page(token: str) -> dict:
        if (paid := service.suppliers.paid_bills(token)) is not None:
            bills = [
                {k: b[k] for k in ("reference", "cents", "at")}
                # as the contract sends it
                | {
                    "number": str(int(json.loads(b["keys"])[0][:16], 16)),
                    "link": ledger.explorer(b["tx"]),
                    "parts": service.batches.passed_on(b["id"]),
                    "key": json.loads(b["keys"])[0],
                }
                for b in paid
            ]
            waiting: list[dict[str, Any]] = [
                dict(b) | {"parts": service.batches.passed_on(b["id"])} for b in service.suppliers.waiting_bills(token)
            ]
            return {
                "company": service.company.name,
                "bills": bills,
                "waiting": waiting,
                "room": service.batches.room(waiting[0]["id"]) if waiting else 0,
                "free": service.batches.free() if waiting else 0,
                "address": ledger.address,
                "bank": ledger.bank,
            }
        _, supplier = service.suppliers.invited(token)
        return {
            "supplier": supplier["name"],
            "company": service.company.name,
            "address": ledger.address,
            "payee": supplier["payee_hash"],
            "paid_at": supplier["address"] or "",
        }

    @app.get("/api/part/<key>")
    def part_of_a_bill(key: str) -> dict:
        """What the one sees who is paid with a bill. The key is on the ledger, and names no supplier."""
        line = service.batches.of_key(key) or abort(404)
        _, aside = service.batches.read_parts(line["id"])
        return {
            "company": service.company.name,
            "address": ledger.address,
            "paid": [p | {"link": ledger.explorer(p["tx"])} for p in service.batches.passed_on(line["id"]) if p["tx"]],
            "date": line["date"],
            "least": -(-line["cents"] // 20),
            "aside": aside.parts,
            "locked": aside.locked,
            "contract": f"{ledger.explorer_site}/contract/{ledger.address}" if ledger.explorer_site else "",
            "bank": ledger.bank,
        }

    # A company without a wallet makes one here. The link is the permission, and its code signs the new address.
    @app.get("/api/wallet/<token>")
    def wallet(token: str) -> dict:
        found = service.supplier_page.wallet(token)
        said = {k: found[k] for k in ("address", "said")}
        said["key"] = (
            found["key"] if service.batches.of_key(found["key"]) else ""
        )  # a bill that paid nobody yet has no page
        return said | {"company": service.company.name, "contract": ledger.address}

    @app.post("/api/wallet/<token>/<step>")
    def wallet_step(token: str, step: str) -> dict:
        body = request.get_json()
        address = str(body.get("address", ""))
        if step == "next":
            return service.supplier_page.next_wallet(token, address, signature_in(body, "said")) or {"done": True}
        if step == "signed":
            tx = service.supplier_page.signed_wallet(token, str(body.get("id", "")), address, signature_in(body))
            return {"tx": ledger.explorer(tx)}
        abort(404)

    @app.post("/api/part/<key>/<step>")
    def part_step(key: str, step: str) -> dict:
        """Who has a part pays on with it. Only a signature with its own wallet counts."""
        body = request.get_json()
        owner = str(body.get("address", ""))
        if step == "pass":
            return service.supplier_page.about_part(key, owner, str(body.get("to", "")), int(body.get("cents", 0)))
        if step == "wallet":
            line = service.batches.of_key(key) or abort(404)
            if owner not in service.batches.read_parts(line["id"])[1].parts:
                raise Problem("Only a company that has a part of this bill can do this.")
            return {"token": service.supplier_page.ask_wallet(line["id"], str(body.get("code", "")))}
        if step == "next":  # `address` is the company's own contract. What it pays, its own approvers signed for
            service.supplier_page.follow(key, owner, str(body.get("batch", "")), str(body.get("lines", "")))
            return {}
        if step == "signed":
            tx = service.supplier_page.signed_part(str(body.get("id", "")), owner, signature_in(body))
            return {"tx": ledger.explorer(tx)}
        abort(404)

    @app.post("/api/supplier/<token>/<step>")
    def supplier_step(token: str, step: str) -> dict:
        body = request.get_json()
        address = str(body.get("address", ""))
        if step == "next":
            return service.supplier_page.next(token, address, signature_in(body, "code"), bool(body.get("lost")))
        if step == "bill":
            cents, to = int(body.get("cents", 0)), str(body.get("to", ""))
            return service.supplier_page.about_bill(token, int(body["line"]), cents, to, bool(body.get("waits")))
        if step == "wallet":
            if int(body["line"]) not in [bill["id"] for bill in service.suppliers.waiting_bills(token)]:
                raise Problem("This bill does not wait for its day any more.")
            return {"token": service.supplier_page.ask_wallet(int(body["line"]), str(body.get("code", "")))}
        if step == "bill-signed":
            tx = service.supplier_page.signed_bill(token, str(body.get("id", "")), address, signature_in(body))
            return {"tx": ledger.explorer(tx)}
        if step == "signed":
            result, tx = service.supplier_page.signed(token, str(body.get("id", "")), address, signature_in(body))
            if result == "done":
                service.batches.send_ready()
            return {"result": result, "tx": ledger.explorer(tx)}
        abort(404)
