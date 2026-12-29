"""Orders, suppliers, and the supplier's own page behind a private link."""

import json

from flask import abort, g, request

from ..core import Problem, ask_ledger
from ..orders import alike
from . import rows, signature_in


def add_suppliers(app, service, needs, pages):
    store, ledger = service.store, service.ledger

    @app.get("/api/orders")
    @needs()
    def orders():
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
    def note_order():
        *said, account = (
            str(request.get_json().get(k) or "") for k in ("supplier", "amount", "contact", "signature", "account")
        )
        order = service.orders.note(g.user, *said)
        return {"id": order, "account": service.orders.expect_account(order, account)}

    @app.post("/api/orders/<int:order_id>/link")
    @needs()
    def link(order_id):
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
    def same(order_id):
        """This account is one more of a supplier whom the company pays already. The money goes where that supplier said, so
        it does not matter when the order was written down."""
        account = str(request.get_json().get("account", ""))
        known = service.orders.known(service.orders.own(g.user, order_id), account)
        if not known:
            raise Problem("Nobody here pays the contact of this order yet.")
        service.supplier_page.attach_account(g.user["name"], account, known)
        store.run("UPDATE orders SET account=? WHERE id=?", known, order_id)
        return {}

    @app.get("/api/suppliers")
    @needs()
    def suppliers():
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
            supplier["expected"] = rows(store.all("SELECT * FROM expected WHERE supplier_id=?", supplier["id"]))
        return {"rows": found}

    @app.post("/api/suppliers/unexpect")
    @needs("approver")
    def unexpect():
        body = request.get_json()
        service.releasing.stop_expecting(g.user, str(body["supplier"]), int(body["cents"]))
        return {}

    # The supplier's own page. The private link is the permission; there is no sign-in.
    @app.get("/api/supplier/<token>")
    def supplier_page(token):
        if (paid := service.suppliers.paid_bills(token)) is not None:
            bills = [
                {k: b[k] for k in ("reference", "cents", "at")}
                # as the contract sends it
                | {"number": str(int(json.loads(b["keys"])[0][:16], 16)), "link": ledger.explorer(b["tx"])}
                for b in paid
            ]
            return {"company": service.company.name, "bills": bills}
        _, supplier = service.suppliers.invited(token)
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
            return service.supplier_page.next(token, address, signature_in(body, "code"), bool(body.get("lost")))
        if step == "signed":
            result, tx = service.supplier_page.signed(token, str(body.get("id", "")), address, signature_in(body))
            if result == "done":
                service.batches.send_ready()
            return {"result": result, "tx": ledger.explorer(tx)}
        abort(404)
