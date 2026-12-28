"""What the fingerprint wallets ask. Its library is built in ../../wallet, its page is with the others."""

from flask import Blueprint, request

from .core import Problem


def wallet_pages(wallets):
    pages = Blueprint("wallet", __name__, url_prefix="/api/wallet")

    @pages.before_request
    def only_with_a_network():
        if not wallets.ledger.passkeys:
            raise Problem("Practice mode has no fingerprint wallets, because they live on the network.")
        if request.endpoint != "wallet.relay_approver" and not wallets.ledger.is_open():
            raise Problem("The company account is not open yet.")

    @pages.get("/settings")
    def settings():
        return wallets.settings()

    @pages.get("/passkey/<passkey>")
    def by_passkey(passkey):
        return wallets.for_passkey(passkey)

    @pages.get("/index/api/lookup/<passkey>")
    def lookup(passkey):
        return wallets.lookup(passkey)

    @pages.get("/index/api/contract/<address>")
    def rules(address):
        """The library asks which rules a wallet has. We keep no such list, so it reads them from the network itself."""
        return {"summary": {}, "contextRules": []}

    @pages.get("/invite/<token>")
    def by_invite(token):
        return wallets.for_invite(token)

    @pages.post("/approver/<token>/relay")
    def relay_approver(token):
        body = request.get_json()
        return {"success": True, "hash": wallets.make_for_approver(body.get("func"), body.get("auth"), token)}

    @pages.post("/relay")
    @pages.post("/invite/<token>/relay")
    def relay(token=None):
        body = request.get_json()
        return {"success": True, "hash": wallets.pay_fee(body.get("func"), body.get("auth"), token)}

    return pages
