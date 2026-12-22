"""The supplier's wallet pages and their small JSON interface. The pages are built from ../../wallet (see its README)."""

import base64
import hashlib
import json
import re
from pathlib import Path

from flask import Blueprint, Response, abort, redirect, request, send_from_directory

from .core import Problem
from .ledger.testnet import RPC

BUILT = Path(__file__).resolve().parents[2] / "wallet" / "built"
FILES = ("wallet.js", "app.js", "shared.js", "page.css", "LICENSES.txt")
OTHERS = "https://horizon-testnet.stellar.org https://friendbot.stellar.org"


def site_address(configured=""):
    """Where people reach this server. Passkeys work only under a name, never under a number such as 127.0.0.1."""
    return (configured or request.host_url.replace("//127.0.0.1", "//localhost", 1)).rstrip("/")


def go_to_name():
    """Sends a browser that came by number to the same page under the name localhost."""
    if request.host.split(":")[0] == "127.0.0.1":
        return redirect(site_address() + request.full_path.rstrip("?"))


def wallet_pages(wallets):
    pages = Blueprint("wallet", __name__, url_prefix="/wallet")

    @pages.before_request
    def only_with_a_network():
        if request.endpoint == "wallet.file":
            return
        if not wallets.ledger.passkeys:
            raise Problem("Practice mode has no fingerprint wallets, because they live on the network.")
        if not wallets.ledger.is_open():
            raise Problem("The company account is not open yet.")

    @pages.get("/")
    def page():
        return go_to_name() or _page((BUILT / "index.html").read_text())

    @pages.get("/recover.html")
    def recover():
        settings = json.dumps(wallets.settings()).replace("<", "\\u003c")
        return _page((BUILT / "recover.html").read_text().replace("{/*settings*/}", settings, 1), OTHERS)

    def _page(html, more=""):
        """Inline scripts and styles run only if they are exactly the ones in the file."""

        def allowed(tag):
            texts = re.findall(rf"<{tag}(?: type=\"module\")?>(.+?)</{tag}>", html, re.DOTALL)
            return " ".join(
                [
                    "'self'",
                    *(f"'sha256-{base64.b64encode(hashlib.sha256(t.encode()).digest()).decode()}'" for t in texts),
                ]
            )

        return Response(
            html,
            mimetype="text/html",
            headers={
                "Content-Security-Policy": (
                    f"default-src 'none'; script-src {allowed('script')}; style-src {allowed('style')}; img-src 'self' data:; "
                    f"connect-src 'self' {RPC} {more}; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
                )
            },
        )

    @pages.get("/<name>")
    def file(name):
        return send_from_directory(BUILT, name) if name in FILES else abort(404)

    @pages.get("/api/settings")
    def settings():
        return wallets.settings()

    @pages.get("/api/wallet/<passkey>")
    def by_passkey(passkey):
        return wallets.for_passkey(passkey)

    @pages.get("/api/index/api/lookup/<passkey>")
    def lookup(passkey):
        return wallets.lookup(passkey)

    @pages.get("/api/index/api/contract/<address>")
    def rules(address):
        """The library asks which rules a wallet has. We keep no such list, so it reads them from the network itself."""
        return {"summary": {}, "contextRules": []}

    @pages.get("/api/invite/<token>")
    def by_invite(token):
        return wallets.for_invite(token)

    @pages.post("/api/invite/<token>/skip-backup")
    def skip_backup(token):
        wallets.skip_backup(token)
        return {}

    @pages.post("/api/invite/<token>/change")
    def change(token):
        wallets.service.supplier_lost_wallet(token)
        return {}

    @pages.post("/api/relay")
    @pages.post("/api/invite/<token>/relay")
    def relay(token=None):
        body = request.get_json()
        return {"success": True, "hash": wallets.pay_fee(body.get("func"), body.get("auth"), token)}

    return pages
