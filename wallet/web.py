"""The supplier pages and their small JSON API."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from stellar_sdk.exceptions import SdkError

from invites import Refused
from sponsor import Sponsor

MAX_BODY = 64_000
NETWORK = "https://soroban-testnet.stellar.org https://horizon-testnet.stellar.org https://friendbot.stellar.org"
POLICY = (f"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; "
          f"connect-src 'self' {NETWORK}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def make_server(sponsor: Sponsor, built: Path, host="127.0.0.1", port=0):
    """`built` holds index.html, app.js and recover.html from `npm run build`."""
    settings = json.dumps(sponsor.settings()).replace("<", "\\u003c")
    pages = {
        "/": ((built / "index.html").read_bytes(), "text/html; charset=utf-8"),
        "/app.js": ((built / "app.js").read_bytes(), "text/javascript"),
        "/recover.html": ((built / "recover.html").read_text().replace("{/*settings*/}", settings, 1).encode(),
                          "text/html; charset=utf-8"),
    }

    def get(path: list[str]):
        match path:
            case ["invite", code]:
                return sponsor.invite_info(sponsor.store.invite(code))
            case ["invite", code, "link"]:
                return sponsor.link_request(sponsor.store.invite(code))
            case ["wallet", passkey]:
                return sponsor.wallet_info(passkey)
            case ["index", "api", "lookup", passkey]:
                return sponsor.find_wallet(passkey)
            case ["settings"]:
                return sponsor.settings()
        raise KeyError(path)

    def post(path: list[str], body: dict):
        match path:
            case ["relay"]:
                return {"success": True, "hash": sponsor.relay(body["func"], body["auth"])}
            case ["invite", code, *rest]:
                invite = sponsor.store.invite(code)
                match rest:
                    case ["relay"] if invite["passkey"] is None:
                        return {"success": True, "hash": sponsor.create(invite, body["func"], body["auth"])}
                    case ["relay"]:
                        return {"success": True, "hash": sponsor.relay(body["func"], body["auth"])}
                    case ["skip-backup"]:
                        sponsor.store.skip_backup(invite["passkey"])
                        return {}
                    case ["link"]:
                        sponsor.accept_link(invite, body["entry"])
                        return {}
                    case ["change"]:
                        sponsor.accept_change(invite)
                        return {}
        raise KeyError(path)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # request paths hold private codes

        def do_GET(self):
            if self.path in pages:
                return self._send(200, *pages[self.path])
            self._api(lambda path: get(path))

        def do_POST(self):
            def work(path):
                length = int(self.headers.get("Content-Length", 0))
                if length > MAX_BODY:
                    raise Refused("Too much data.")
                return post(path, json.loads(self.rfile.read(length)))
            self._api(work)

        def _api(self, work):
            try:
                api, *path = self.path.strip("/").split("/")
                if api != "api":
                    raise KeyError(self.path)
                status, reply = 200, work(path)
            except Refused as why:
                status, reply = 400, {"success": False, "error": str(why)}
            except (KeyError, ValueError, TypeError, AttributeError, IndexError):
                status, reply = 400, {"success": False, "error": "Bad request."}
            except (OSError, SdkError):
                status, reply = 502, {"success": False, "error": "Stellar did not answer. Reload this page in two minutes."}
            self._send(status, json.dumps(reply).encode(), "application/json")

        def _send(self, status, body, kind):
            self.send_response(status)
            for name, value in {
                "Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": POLICY,
            }.items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                pass  # the page was closed; the chain keeps the result

    return ThreadingHTTPServer((host, port), Handler)
