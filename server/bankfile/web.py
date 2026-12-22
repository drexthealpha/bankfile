"""The web screens. Every page is plain HTML; the only script signs with a key that stays in the browser."""
import base64
import binascii
import functools
import hashlib
import hmac
import json
import secrets
import time

import segno
from flask import Flask, Response, abort, g, redirect, render_template, request, url_for
from markupsafe import Markup
from stellar_sdk import Asset, Keypair, Network, TextMemo
from stellar_sdk.exceptions import BadSignatureError
from stellar_sdk.sep.stellar_uri import PayStellarUri

from readers import table
from readers.xmlsafe import MAX_BYTES
from . import rules
from .ledger import LedgerDown, LedgerRefused
from .ledger.testnet import lumens
from .service import Problem
from .wallet_web import site_address, wallet_pages

SESSION_SECONDS = 8 * 3600
TRIES, TRY_WINDOW = 5, 15 * 60
COOKIE = "bankfile_session"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def password_ok(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    found = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
    return hmac.compare_digest(found, digest)


NO_USER = hash_password(secrets.token_hex(16))  # so an unknown name takes as long as a wrong password


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_app(service, https=False, demo=False, site=""):
    """`site`: the address people type, such as https://pay.example.com. Private links are made for it."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES + 100_000
    store, ledger = service.store, service.ledger
    app.jinja_env.filters["money"] = rules.money
    app.jinja_env.filters["lumens"] = lumens
    app.jinja_env.filters["numbers_in"] = rules.numbers_in
    app.jinja_env.filters["day"] = lambda seconds: time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(seconds))

    # ---- sessions and access ----

    @app.before_request
    def load_user():
        g.user = g.session = None
        token = request.cookies.get(COOKIE)
        if token:
            g.session = store.one("SELECT * FROM sessions WHERE token=? AND expires>?", digest(token), int(time.time()))
        if g.session:
            g.user = store.one("SELECT * FROM users WHERE id=?", g.session["user_id"])

    @app.after_request
    def safe_headers(response):
        response.headers.setdefault("Content-Security-Policy",
            f"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' {ledger.network}; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    def needs(*roles):
        """Allow only signed-in people with one of these roles, and check the form token on every change."""
        def wrap(view):
            @functools.wraps(view)
            def inner(*args, **kwargs):
                if not g.user:
                    return redirect(url_for("login"))
                if roles and g.user["role"] not in roles:
                    abort(403)
                if request.method == "POST":
                    sent = request.headers.get("X-Csrf") or request.form.get("csrf", "")
                    if not hmac.compare_digest(sent, g.session["csrf"]):
                        abort(403)
                return view(*args, **kwargs)
            return inner
        return wrap

    @app.context_processor
    def shared():
        return {"user": g.get("user"), "csrf": g.session["csrf"] if g.get("session") else "", "company": service.company,
                "ledger_label": ledger.label, "practice": ledger.practice, "explorer": ledger.explorer}

    @app.errorhandler(Problem)
    def problem(error):
        if request.is_json or request.path.startswith("/wallet/api/"):
            why = error.__cause__
            refusal = {"code": why.code, "name": why.name, "text": str(why)} if isinstance(why, LedgerRefused) else None
            return {"problem": str(error), "error": str(error), "refusal": refusal}, 400  # `error`: for the wallet library
        return render_template("problem.html", text=str(error)), 400

    @app.errorhandler(LedgerDown)
    def no_ledger(error):
        return problem(Problem(f"The ledger cannot be reached now. Nothing was changed. {error}"))

    @app.errorhandler(413)
    def too_big(_):
        return render_template("problem.html", text="The file is too large."), 413

    @app.errorhandler(403)
    def forbidden(_):
        return render_template("problem.html", text="You may not do this, or the page was open too long."), 403

    @app.errorhandler(404)
    def missing(_):
        return render_template("problem.html", text="This page does not exist."), 404

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("login.html")
        name, now = request.form.get("name", "").strip().lower()[:50], int(time.time())
        failures = store.one("SELECT COUNT(*) AS n FROM login_failures WHERE name=? AND at>?", name, now - TRY_WINDOW)["n"]
        if failures >= TRIES:
            return render_template("login.html", error="Too many tries. Wait 15 minutes."), 429
        user = store.one("SELECT * FROM users WHERE name=?", name)
        if not password_ok(request.form.get("password", ""), user["password"] if user else NO_USER) or not user:
            store.run("INSERT INTO login_failures VALUES(?,?)", name, now)
            return render_template("login.html", error="Wrong name or password."), 401
        token = secrets.token_urlsafe(32)
        with store.change():
            store.run("DELETE FROM sessions WHERE expires<?", now)
            store.run("DELETE FROM login_failures WHERE name=? OR at<?", name, now - TRY_WINDOW)
            store.run("INSERT INTO sessions VALUES(?,?,?,?)", digest(token), user["id"], secrets.token_urlsafe(24),
                      now + SESSION_SECONDS)
        response = redirect(url_for("home"))
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="Strict", secure=https)
        return response

    @app.post("/logout")
    @needs()
    def logout():
        store.run("DELETE FROM sessions WHERE token=?", g.session["token"])
        return redirect(url_for("login"))

    # ---- home, account ----

    @app.get("/")
    @needs()
    def home():
        is_open = ledger.is_open()
        files = store.all(
            "SELECT f.*, COUNT(l.id) AS n, COALESCE(SUM(l.state='paid'),0) AS paid, COALESCE(SUM(l.state='held'),0) AS held,"
            " COALESCE(SUM(l.state='refused'),0) AS refused, COALESCE(SUM(l.state IN ('ready','batched','sending')),0) AS open"
            " FROM files f LEFT JOIN lines l ON l.file_id=f.id GROUP BY f.id ORDER BY f.id DESC LIMIT 100")
        waiting = store.all("SELECT * FROM batches WHERE state='waiting' ORDER BY id")
        balance = paused = left = fees = None
        if is_open:
            fees = service._ledger(service.fee_report)
            balance, paused, left = (service._ledger(call) for call in (ledger.balance, ledger.paused, ledger.left_for_one))
        return render_template("home.html", is_open=is_open, files=files, waiting=waiting, balance=balance, paused=paused, left=left, fees=fees,
                               approvers=store.all("SELECT * FROM users WHERE role='approver' ORDER BY id"),
                               ready=len(service.approvers()) >= 2)

    @app.post("/account/open")
    @needs("approver")
    def open_account():
        service.open_account(g.user["name"])
        return redirect(url_for("home"))

    @app.post("/me/key")
    @needs("approver")
    def register_key():
        body = request.get_json()
        address, signature = str(body.get("address", "")), _signature(body)
        if g.user["address"]:
            raise Problem("You already have an approval key.")
        try:
            Keypair.from_public_key(address).verify(
                hashlib.sha256(f"bankfile approval key {address} {g.session['csrf']}".encode()).digest(), signature)
        except (ValueError, BadSignatureError):
            raise Problem("The key check failed.") from None
        store.run("UPDATE users SET address=? WHERE id=?", address, g.user["id"])
        store.note(g.user["name"], f"made approval key {address}")
        return {"ok": True}

    def _signature(body):
        try:
            return base64.b64decode(str(body.get("signature", "")), validate=True)
        except (binascii.Error, ValueError):
            raise Problem("The signature is not readable.") from None

    @app.post("/sign/begin")
    @needs("approver")
    def sign_begin():
        body = request.get_json()
        return service.begin(g.user, str(body["purpose"]), str(body.get("subject", "")))

    @app.post("/sign/finish")
    @needs("approver")
    def sign_finish():
        body = request.get_json()
        return {"tx": service.finish(g.user, str(body["id"]), _signature(body))}

    @app.get("/approvers")
    @needs()
    def approvers():
        """Who may approve. Two approvers together can replace, add or remove one."""
        current = service._ledger(ledger.approvers) if ledger.is_open() else []
        return render_template("approvers.html", people=service.approvers(), current=current, now=time.time(),
                               changes=service.approver_changes() if current else [], wait=ledger.change_wait)

    # ---- files and lines ----

    @app.post("/files")
    @needs("preparer")
    def upload():
        file = request.files.get("file")
        if not file or not file.filename:
            raise Problem("Choose a file first.")
        return redirect(url_for("file_page", file_id=service.upload(g.user["name"], file.filename, file.read())))

    @app.get("/files/<int:file_id>")
    @needs()
    def file_page(file_id):
        file = store.one("SELECT * FROM files WHERE id=?", file_id) or abort(404)
        for batch in store.all("SELECT id FROM batches WHERE file_id=? AND state IN ('waiting','approved')", file_id):
            service.read_batch(batch["id"])
        lines = store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file_id)
        batches = store.all("SELECT * FROM batches WHERE file_id=? ORDER BY id DESC", file_id)
        approvals = {b["id"]: store.all("SELECT * FROM approvals WHERE batch_id=?", b["id"]) for b in batches}
        return render_template("file.html", file=file, lines=lines, batches=batches, approvals=approvals,
                               notes=json.loads(file["notes"]))

    @app.route("/files/<int:file_id>/columns", methods=["GET", "POST"])
    @needs("preparer")
    def columns(file_id):
        """The clerk confirms which column is which. Asked once per header row."""
        file = store.one("SELECT * FROM files WHERE id=? AND state='columns'", file_id)
        if not file:
            return redirect(url_for("file_page", file_id=file_id))
        form = request.form
        answers = {k: form[k] for k in ("sheet", "encoding", "delimiter", "decimal", "date_order") if form.get(k)}
        if form.get("currency_text", "").strip() and not form.get("currency_column"):
            answers["currency"] = form["currency_text"].strip().upper()
        chosen, look, asked = {}, None, False
        if form and all(form.get(k, "") == form.get("shown_" + k, "") for k in ("sheet", "encoding", "delimiter")):
            picked = {f: form.get("currency_column" if f == "currency" else f, "") for f in table.FIELDS}
            chosen = {f: int(at) for f, at in picked.items() if at.isdigit()}
            header_row = int(form["header_row"]) if form.get("header_row", "").isdigit() else None
            try:
                service.confirm_columns(g.user["name"], file_id, chosen, header_row, answers)
                return redirect(url_for("file_page", file_id=file_id))
            except table.NeedsMapping as e:
                look, asked = e.look, True
        look = look or table.layout(file["raw"], *(answers.get(k, "") for k in ("sheet", "encoding", "delimiter")))
        return render_template("columns.html", file=file, look=look, chosen=chosen or look.suggested, answers=answers, asked=asked)

    @app.post("/files/<int:file_id>/columns/again")
    @needs("preparer")
    def columns_again(file_id):
        service.choose_columns_again(g.user["name"], file_id)
        return redirect(url_for("columns", file_id=file_id))

    @app.get("/files/<int:file_id>/results")
    @needs()
    def results(file_id):
        name, data = service.table_with_results(file_id)
        kind = "text/csv" if name.lower().endswith((".csv", ".tsv", ".txt")) else \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        answer = Response(data, mimetype=kind)
        answer.headers.set("Content-Disposition", "attachment", filename=f"paid-{name}")
        return answer

    @app.post("/files/<int:file_id>/batch")
    @needs("preparer")
    def make_batch(file_id):
        service.make_batch(g.user["name"], file_id)
        return redirect(url_for("file_page", file_id=file_id))

    @app.post("/files/<int:file_id>/check")
    @needs()
    def check(file_id):
        service.check_lines(file_id)
        return redirect(url_for("file_page", file_id=file_id))

    @app.get("/files/<int:file_id>/status.xml")
    @needs()
    def status_file(file_id):
        return _xml(service.status_report(file_id), f"status-file-{file_id}.pain.002.xml")

    @app.post("/batches/<int:batch_id>/withdraw")
    @needs("preparer")
    def withdraw(batch_id):
        service.withdraw(g.user["name"], batch_id)
        return redirect(url_for("file_page", file_id=service._batch(batch_id)["file_id"]))

    @app.post("/lines/<int:line_id>/<action>")
    @needs()
    def line_action(line_id, action):
        line = store.one("SELECT * FROM lines WHERE id=?", line_id) or abort(404)
        if action == "reference":
            service.set_references(g.user["name"], line_id,
                                   list(zip(request.form.getlist("reference"), request.form.getlist("amount"))))
        elif action == "clear":
            service.clear_doubt(g.user, line_id, request.form.get("reason", ""), bool(request.form.get("expected")))
        elif action == "reject":
            service.reject(g.user["name"], line_id)
        elif action == "again":
            service.try_again(g.user["name"], line_id)
        else:
            abort(404)
        return redirect(url_for("file_page", file_id=line["file_id"]))

    # ---- suppliers ----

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
        changes = {r["id"]: service._ledger(ledger.change, bytes.fromhex(r["payee_hash"])) for r in rows
                   if r["state"] == "linked"} if ledger.is_open() else {}
        return render_template("suppliers.html", rows=rows, accounts=accounts, changes=changes, expected=expected, link=link, link_for=link_for)

    @app.post("/suppliers/invite")
    @needs("approver")
    def invite():
        token = service.invite(g.user, request.form["supplier"])
        return _suppliers(site_address(site) + url_for("enrol", token=token), service._supplier(request.form["supplier"])["name"])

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
        return render_template("enrol.html", supplier=supplier, linked=supplier["state"] == "linked", token=token, passkeys=ledger.passkeys)

    @app.post("/supplier/<token>/<step>")
    def enrol_step(token, step):
        body = request.get_json()
        if step == "next":
            return service.supplier_next(token, str(body.get("address", "")))
        if step == "signed":
            address = str(body.get("address", ""))
            result, tx = service.supplier_signed(token, str(body.get("id", "")), address, _signature(body))
            return {"result": result, "tx": tx}
        if step == "lost":
            service.supplier_lost_wallet(token)
            return {"result": "done"}
        abort(404)

    # ---- customers pay ----

    @app.get("/pay")
    def pay_page():
        """Public: turns the reference on an invoice into something a wallet can pay. It never says whether an invoice
        exists, and it asks nothing about the customer."""
        reference, amount = request.args.get("reference", ""), request.args.get("amount", "")
        link = picture = error = None
        address = ledger.receiver() if ledger.is_open() else ""
        if address and (reference or amount):
            try:
                reference, cents = service.payment_request(reference, amount)
            except Problem as e:
                error = str(e)
            else:
                amount = rules.money(cents)
                link = PayStellarUri(address, amount=amount, asset=Asset(*ledger.asset.split(":")), memo=TextMemo(reference),
                                     message=f"Invoice of {service.company.name}"[:300], network_passphrase=Network.TESTNET_NETWORK_PASSPHRASE).to_uri()
                picture = Markup(segno.make(link, error="m", micro=False).svg_inline(omitsize=True, border=4, title="Payment code for your wallet"))
        return render_template("pay.html", address=address, asset=ledger.asset, reference=reference, amount=amount, link=link,
                               picture=picture, error=error, sure=bool(rules.creditor_reference(reference)))

    # ---- statements and log ----

    @app.route("/statements", methods=["GET", "POST"])
    @needs()
    def statements():
        if request.method == "POST":
            service.make_statement(g.user["name"])
            return redirect(url_for("statements"))
        moves = service.book_balance()[1] if ledger.is_open() else []
        received = store.all("SELECT * FROM movements WHERE kind='deposit' ORDER BY id DESC LIMIT 100")
        return render_template("statements.html", moves=moves, received=received, sound=rules.creditor_reference,
                               rows=store.all("SELECT id, opening, closing, made_at FROM statements ORDER BY id DESC"))

    @app.get("/statements/<int:number>.xml")
    @needs()
    def statement_file(number):
        row = store.one("SELECT xml FROM statements WHERE id=?", number) or abort(404)
        return _xml(row["xml"], f"statement-{number}.camt.053.xml")

    def _xml(data, name):
        return Response(data, mimetype="application/xml", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/log")
    @needs()
    def log():
        return render_template("log.html", rows=store.all("SELECT * FROM log ORDER BY id DESC LIMIT 500"))

    app.register_blueprint(wallet_pages(service.wallets))
    if demo:
        from .demo import add_demo
        add_demo(app, service, digest)

    return app
