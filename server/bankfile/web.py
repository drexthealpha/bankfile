"""The web server: who is signed in, and how a problem is told. It answers with data only. The pages that people see come
from another address (../../pages), so that whoever takes over this server cannot change what an approver signs."""

from __future__ import annotations

import functools
import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from flask import Flask, Response, abort, g, request, send_from_directory

from bankfiles.xmlsafe import MAX_BYTES

from .api.files import add_files
from .api.money import add_money
from .api.office import add_office
from .api.suppliers import add_suppliers
from .core import Problem
from .ledger import LedgerDown, LedgerRefused

if TYPE_CHECKING:
    from .service import Service
    from .store import Store

PAGES = Path(__file__).resolve().parents[2] / "pages"
SESSION_SECONDS = 8 * 3600
TRIES, TRY_WINDOW = 5, 15 * 60


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def new_password(stores: list[Store], name: str, role: str = "") -> str:
    """A new password for someone, or for a new person with this work. It is shown once."""
    password, work = secrets.token_urlsafe(9), ("preparer", "approver", "colleague")
    for store in stores:
        if store.run("UPDATE users SET password=? WHERE name=?", hash_password(password), name).rowcount:
            store.run("DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE name=?)", name)
        elif name.isalnum() and role in work:
            store.run("INSERT INTO users(name, role, password) VALUES(?,?,?)", name, role, hash_password(password))
        else:
            raise Problem("A new name has only letters and digits, and a work.")
    return password


def password_ok(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    found = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
    return hmac.compare_digest(found, digest)


NO_USER = hash_password(secrets.token_hex(16))  # so an unknown name takes as long as a wrong password


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_pages() -> Flask:
    """The pages, for a trial on one computer. A company puts the same folder on a web address of its own choice."""
    app = Flask(__name__, static_folder=None)

    @app.get("/", defaults={"name": "index.html"})
    @app.get("/<path:name>")
    def page(name: str) -> Response:
        return send_from_directory(PAGES, name)

    @app.after_request
    def fresh(response: Response) -> Response:
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"  # the rest is in the page itself
        return response

    return app


def create_app(service: Service, pages: str = "", demo: bool = False) -> Flask:
    """`pages`: the address of the pages. Only they may ask this server from a browser."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES + 100_000
    app.json.sort_keys = False  # type: ignore[attr-defined]  # Flask's own way, on its default class
    store, ledger = service.store, service.ledger
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(pages))

    # ---- sessions and access ----

    @app.before_request
    def load_user() -> None:
        """The page sends its code in a header, never in a cookie, so no other page can use it."""
        g.user = g.session = None
        kind, _, token = request.headers.get("Authorization", "").partition(" ")
        if kind == "Bearer" and token:
            g.session = store.one("SELECT * FROM sessions WHERE token=? AND expires>?", digest(token), int(time.time()))
        if g.session:
            g.user = store.one("SELECT * FROM users WHERE id=?", g.session["user_id"])

    @app.after_request
    def headers(response: Response) -> Response:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Headers"] = (
            "Authorization, Content-Type, X-Demo-Person, X-Client-Name, X-Client-Version"  # the last two: wallet library
        )
        response.headers["Access-Control-Expose-Headers"] = "Content-Disposition"
        response.headers["Access-Control-Max-Age"] = "7200"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def needs(*roles: Any) -> Any:
        """Allow only signed-in people, with one of these roles if any is named."""

        def wrap(view: Callable) -> Callable:
            @functools.wraps(view)
            def inner(*args: Any, **kwargs: Any) -> Any:
                if not g.user:
                    abort(401)
                if roles and g.user["role"] not in roles:
                    abort(403)
                return view(*args, **kwargs)

            return inner

        return wrap

    @app.errorhandler(Problem)
    def problem(error: Exception) -> tuple[dict, int]:
        why = error.__cause__
        refusal = {"code": why.code, "name": why.name, "text": str(why)} if isinstance(why, LedgerRefused) else None
        return {"problem": str(error), "error": str(error), "refusal": refusal}, 400  # `error`: for the wallet library

    @app.errorhandler(LedgerDown)
    def no_ledger(error: Exception) -> tuple[dict, int]:
        return problem(Problem(f"The ledger cannot be reached now. Nothing was changed. {error}"))

    for status, text in {
        401: "Sign in first.",
        403: "You may not do this.",
        404: "This does not exist.",
        413: "The file is too large.",
    }.items():
        app.register_error_handler(status, lambda _, status=status, text=text: ({"problem": text}, status))

    def start_session(user_id: Any) -> Any:
        """The code that a page sends with everything it asks from now on."""
        token = secrets.token_urlsafe(32)
        expires = int(time.time()) + SESSION_SECONDS
        store.run("INSERT INTO sessions VALUES(?,?,?,?)", digest(token), user_id, secrets.token_urlsafe(24), expires)
        return token

    @app.get("/api/about")
    def about() -> dict:
        """What every page needs to know, also before anybody signs in."""
        return {
            "company": service.company.name,
            "id": service.company.id,
            "currency": service.company.currency,
            "practice": ledger.practice,
            "explorer": ledger.explorer_site,
            "open": ledger.is_open(),
            "contract": ledger.address if ledger.is_open() else "",
            "demo": demo,
        }

    @app.post("/api/login")
    def login() -> dict | tuple[dict, int]:
        body, now = request.get_json(), int(time.time())
        name = str(body.get("name", "")).strip().lower()[:50]
        failed = store.one("SELECT COUNT(*) AS n FROM login_failures WHERE name=? AND at>?", name, now - TRY_WINDOW)
        if failed["n"] >= TRIES:
            return {"problem": "Too many tries. Wait 15 minutes."}, 429
        user = store.one("SELECT * FROM users WHERE name=?", name)
        if not password_ok(str(body.get("password", "")), user["password"] if user else NO_USER) or not user:
            store.run("INSERT INTO login_failures VALUES(?,?)", name, now)
            return {"problem": "Wrong name or password."}, 400
        with store.change():
            store.run("DELETE FROM sessions WHERE expires<?", now)
            store.run("DELETE FROM login_failures WHERE name=? OR at<?", name, now - TRY_WINDOW)
            return {"token": start_session(user["id"])}

    @app.post("/api/logout")
    @needs()
    def logout() -> dict:
        store.run("DELETE FROM sessions WHERE token=?", g.session["token"])
        return {}

    @app.post("/api/people")
    @needs("approver")
    def give_password() -> dict:
        name, role = (str(request.get_json().get(k, "")).strip().lower() for k in ("name", "role"))
        password = new_password([store, *service.judging.beside], name, role)
        store.note(g.user["name"], f"gave {name} a new password")
        return {"password": password}

    add_office(app, service, needs)
    add_files(app, service, needs)
    add_suppliers(app, service, needs, pages)
    add_money(app, service, needs, pages)
    if demo:
        from .demo import add_demo

        add_demo(app, service, start_session, pages)
    return app
