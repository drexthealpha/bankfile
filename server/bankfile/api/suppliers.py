"""Orders, suppliers, and the supplier's own page behind a private link."""

import json

from flask import abort, g, request

from ..core import Problem
from ..orders import contact_of
from . import rows, signature_in


def add_suppliers(app, service, needs, pages):
    store, ledger = service.store, service.ledger

    @app.get("/api/orders")
    @needs()
    def orders():
        """What this person wrote down, and what is asked. A bill is shown only to who said before what was ordered, and
        a contact only to who gave it."""
        mine = rows(store.all("SELECT * FROM orders WHERE who=? ORDER BY id DESC", g.user["name"]))
        free = any(not order["account"] for order in mine)
        unknown = service.unknown_accounts()
        for order in mine:
            order["late"] = [s["id"] for s in unknown if service.written_later(order, s["id"])]
        others = store.all("SELECT * FROM orders WHERE who<>? AND account IS NULL AND second=''", g.user["name"])
        return {
            "mine": mine,
            "bills": rows(unknown) if free else [],
            "waiting": len(unknown),
            "second": [
                {"id": o["id"], "who": o["who"], "supplier": o["supplier"], "kind": contact_of(o["contact"])[0]}
                for o in others
                if any(service.written_later(o, s["id"]) for s in unknown)
                and g.user["name"] not in json.loads(o["asked"])
            ],
        }

    @app.post("/api/orders")
    @needs()
    def note_order():
        said = [str(request.get_json().get(name, "")) for name in ("supplier", "amount", "contact", "signature")]
        return {"id": service.note_order(g.user, *said)}

    @app.post("/api/orders/<int:order_id>/second")
    @needs()
    def second(order_id):
        service.second_contact(g.user, order_id, str(request.get_json().get("contact", "")))
        return {}

    @app.post("/api/orders/<int:order_id>/link")
    @needs()
    def link(order_id):
        """After the colleague signed: the private page for the supplier."""
        account = str(request.get_json().get("account", ""))
        vouch = service._ledger(ledger.vouched, bytes.fromhex(service._supplier(account)["payee_hash"]))
        if not vouch or vouch.by != (g.user["address"] or g.user["page"]):
            raise Problem("Sign first that you ordered from this supplier.")
        return {"token": service.make_link(g.user, order_id, account)}

    @app.get("/api/suppliers")
    @needs()
    def suppliers():
        found = rows(store.all("SELECT id, name, state, address, payee_hash FROM suppliers ORDER BY name, id"))
        for supplier in found:
            payee, order = bytes.fromhex(supplier.pop("payee_hash")), service.order_of(supplier["id"])
            linked = supplier["state"] == "linked" and ledger.is_open()
            change = service._ledger(ledger.change, payee) if linked else None
            supplier["change"] = change and {"new": change.new, "by": change.by, "ready_at": change.ready_at}
            supplier["order"] = order and {k: order[k] for k in ("id", "who", "supplier", "cents")}
            supplier["accounts"] = [
                a["account"] for a in store.all("SELECT account FROM accounts WHERE supplier_id=?", supplier["id"])
            ]
            supplier["expected"] = rows(store.all("SELECT * FROM expected WHERE supplier_id=?", supplier["id"]))
        return {"rows": found}

    @app.post("/api/suppliers/unexpect")
    @needs("approver")
    def unexpect():
        body = request.get_json()
        service.stop_expecting(g.user, str(body["supplier"]), int(body["cents"]))
        return {}

    @app.post("/api/suppliers/attach")
    @needs("approver")
    def attach():
        body = request.get_json()
        service.attach_account(g.user["name"], str(body["account"]), str(body["supplier"]))
        return {}

    # The supplier's own page. The private link is the permission; there is no sign-in.
    @app.get("/api/supplier/<token>")
    def supplier_page(token):
        _, supplier = service.invited(token)
        return {
            "supplier": supplier["name"],
            "company": service.company.name,
            "address": ledger.address,
            "payee": supplier["payee_hash"],
            "paid_at": supplier["address"] or "",
            "passkeys": ledger.passkeys,
        }

    @app.post("/api/supplier/<token>/<step>")
    def supplier_step(token, step):
        body = request.get_json()
        address = str(body.get("address", ""))
        if step == "next":
            return service.supplier_next(token, address, signature_in(body, "code"), bool(body.get("lost")))
        if step == "signed":
            result, tx = service.supplier_signed(token, str(body.get("id", "")), address, signature_in(body))
            if result == "done":
                service.send_ready()
            return {"result": result, "tx": ledger.explorer(tx)}
        abort(404)
