"""The list of suppliers, and the supplier's own page behind a private link."""

from flask import abort, g, redirect, render_template, request, url_for

from ..wallet_web import site_address
from . import signature_in


def add_suppliers(app, service, needs, site):
    store, ledger = service.store, service.ledger

    @app.get("/suppliers")
    @needs()
    def suppliers():
        return _suppliers()

    def _suppliers(link=None, link_for=None):
        rows = store.all("SELECT * FROM suppliers ORDER BY name, id")
        accounts = {}
        for a in store.all("SELECT * FROM accounts"):
            accounts.setdefault(a["supplier_id"], []).append(a["account"])
        expected = store.all("SELECT * FROM expected ORDER BY cents")
        changes = (
            {
                r["id"]: service._ledger(ledger.change, bytes.fromhex(r["payee_hash"]))
                for r in rows
                if r["state"] == "linked"
            }
            if ledger.is_open()
            else {}
        )
        return render_template(
            "suppliers.html",
            rows=rows,
            accounts=accounts,
            changes=changes,
            expected=expected,
            link=link,
            link_for=link_for,
        )

    @app.post("/suppliers/invite")
    @needs("approver")
    def invite():
        token = service.invite(g.user, request.form["supplier"])
        return _suppliers(
            site_address(site) + url_for("enrol", token=token), service._supplier(request.form["supplier"])["name"]
        )

    @app.post("/suppliers/unexpect")
    @needs("approver")
    def unexpect():
        service.stop_expecting(g.user, request.form["supplier"], int(request.form["cents"]))
        return redirect(url_for("suppliers"))

    @app.post("/suppliers/attach")
    @needs("approver")
    def attach():
        service.attach_account(g.user["name"], request.form["account"], request.form["supplier"])
        return redirect(url_for("suppliers"))

    # The supplier's own page. The private link is the permission; there is no login and no cookie.
    @app.get("/supplier/<token>")
    def enrol(token):
        _, supplier = service.invited(token)
        g.user = None  # a supplier's page has no menu, whoever opens it
        return render_template(
            "enrol.html", supplier=supplier, linked=supplier["state"] == "linked", token=token, passkeys=ledger.passkeys
        )

    @app.post("/supplier/<token>/<step>")
    def enrol_step(token, step):
        body = request.get_json()
        if step == "next":
            return service.supplier_next(token, str(body.get("address", "")))
        if step == "signed":
            address = str(body.get("address", ""))
            result, tx = service.supplier_signed(token, str(body.get("id", "")), address, signature_in(body))
            return {"result": result, "tx": tx}
        if step == "lost":
            service.supplier_lost_wallet(token)
            return {"result": "done"}
        abort(404)
