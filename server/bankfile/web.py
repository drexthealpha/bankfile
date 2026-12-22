"""The web server: who is signed in, what a page may load, and how a problem is shown. The pages are in screens/.
Every page is plain HTML; the only script signs with a key that stays in the browser."""

import functools
import hashlib
import hmac
import secrets
import time

from flask import Flask, abort, g, redirect, render_template, request, url_for

from bankfiles.xmlsafe import MAX_BYTES

from . import rules
from .ledger import LedgerDown, LedgerRefused
from .ledger.testnet import lumens
from .screens.files import add_files
from .screens.money import add_money
from .screens.office import add_office
from .screens.suppliers import add_suppliers
from .service import Problem
from .wallet_web import wallet_pages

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
        response.headers.setdefault(
            "Content-Security-Policy",
            f"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' {ledger.network}; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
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
        return {
            "user": g.get("user"),
            "csrf": g.session["csrf"] if g.get("session") else "",
            "company": service.company,
            "ledger_label": ledger.label,
            "practice": ledger.practice,
            "explorer": ledger.explorer,
        }

    @app.errorhandler(Problem)
    def problem(error):
        if request.is_json or request.path.startswith("/wallet/api/"):
            why = error.__cause__
            refusal = {"code": why.code, "name": why.name, "text": str(why)} if isinstance(why, LedgerRefused) else None
            return {
                "problem": str(error),
                "error": str(error),
                "refusal": refusal,
            }, 400  # `error`: for the wallet library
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
        failures = store.one("SELECT COUNT(*) AS n FROM login_failures WHERE name=? AND at>?", name, now - TRY_WINDOW)[
            "n"
        ]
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
            store.run(
                "INSERT INTO sessions VALUES(?,?,?,?)",
                digest(token),
                user["id"],
                secrets.token_urlsafe(24),
                now + SESSION_SECONDS,
            )
        response = redirect(url_for("home"))
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="Strict", secure=https)
        return response

    @app.post("/logout")
    @needs()
    def logout():
        store.run("DELETE FROM sessions WHERE token=?", g.session["token"])
        return redirect(url_for("login"))

    add_office(app, service, needs)
    add_files(app, service, needs)
    add_suppliers(app, service, needs, site)
    add_money(app, service, needs)
    app.register_blueprint(wallet_pages(service.wallets))
    if demo:
        from .demo import add_demo

        add_demo(app, service, digest)

    return app
