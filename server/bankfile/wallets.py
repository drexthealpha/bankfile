"""Suppliers' passkey wallets: a fingerprint, face or screen lock on the supplier's own device, and nothing to install.

The company pays the network fees, for a short list of calls only. It never holds a supplier's key and can never open
a supplier's wallet. A wallet without a backup may hold only so much, because a lost phone could lock it for good."""

import time

from stellar_sdk import scval

from . import rules
from .core import DAY, Problem
from .ledger import LedgerRefused, Prepared, passkeys
from .ledger.testnet import PASSPHRASE, RPC

MAX_CALLS = 20  # sponsored calls for one wallet in 24 hours


class Wallets:
    def __init__(self, service):
        self.service, self.store, self.ledger = service, service.store, service.ledger

    # ---- The payment rule ----

    def without_backup(self, addresses):
        """{address: cents in it} of the passkey wallets among these that have no backup now."""
        made_here = [a for a in addresses if a and self.at(a)]
        safe = self.ledger.for_each(self.ledger.has_backup, made_here)
        return self.ledger.for_each(self.ledger.holds, [a for a in made_here if not safe[a]])

    def held_reason(self, inside, more):
        """Why a payment to a wallet without a backup must wait, or "". `inside`: cents in it now. `more`: cents to add,
        with everything else that is on its way to it."""
        limit = self.service.company.no_backup_cents
        if inside + more <= limit:
            return ""
        return (
            f"The supplier's wallet has no backup, and a lost phone could lock it for good. So this company lets at most "
            f"{rules.money(limit)} be in it; it holds {rules.money(inside)} now. Ask the supplier to open the wallet page "
            "and add a backup. The line then becomes ready by itself."
        )

    # ---- What the supplier's page shows ----

    def settings(self):
        state = self.ledger.state
        return {
            "company": self.service.company.name,
            "contract": state["contract"],
            "token": state["token"],
            "rpc": RPC,
            "passphrase": PASSPHRASE,
            "wallet_code": passkeys.WALLET_CODE,
            "verifier": passkeys.PASSKEY_VERIFIER,
            "key_verifier": passkeys.KEY_VERIFIER,
            "limit": rules.money(self.service.company.no_backup_cents),
        }

    def for_invite(self, token):
        """What a private link has reached: create, making, backup, link or change."""
        invite, supplier = self.service.invited(token)
        wallet = self._settled(invite["passkey"])
        if not wallet:
            step = "create"
        elif not wallet["address"]:
            step = "making"
        elif not wallet["skipped_backup"] and not self.ledger.has_backup(wallet["address"]):
            step = "backup"
        else:
            step = "change" if self.ledger.payee(bytes.fromhex(supplier["payee_hash"])) else "link"
        return self._shown(wallet, step) | {"supplier": supplier["name"]}

    def for_passkey(self, passkey):
        """The wallet that a passkey opens, without a private link."""
        wallet = self._row(passkey)
        if not wallet or not wallet["address"]:
            raise Problem("This passkey does not open a wallet here.")
        supplier = self.service._supplier(wallet["supplier_id"])
        linked = self.ledger.payee(bytes.fromhex(supplier["payee_hash"])) == wallet["address"]
        return self._shown(wallet, "ready" if linked else "wait")

    def _shown(self, wallet, step):
        address = wallet and wallet["address"]
        return self.settings() | {
            "step": step,
            "wallet": address,
            "balance": rules.money(self.ledger.holds(address)) if address else "0.00",
            "backup": bool(address) and self.ledger.has_backup(address),
        }

    def lookup(self, passkey):
        """Tells a new device which wallet its passkey opens, in the form that the wallet library asks an index server.
        The library checks the answer against the chain and asks for the passkey before it trusts it."""
        wallet, found = self._row(passkey), []
        if wallet and wallet["address"]:
            found = [
                {
                    "contract_id": wallet["address"],
                    "birth_wasm_hash": passkeys.WALLET_CODE,
                    "current_wasm_hash": passkeys.WALLET_CODE,
                    "derived_address": True,
                    "collision": False,
                    "creation_transaction_hash": wallet["tx"],
                    "creation_ledger": wallet["ledger"],
                    "incomplete": False,
                }
            ]
        return {
            "credentialId": passkey,
            "contracts": found,
            "count": len(found),
            "schema": 2,
            "complete": True,
            "indexed_through_ledger": self.ledger.latest_ledger(),
        }

    # ---- Our records ----

    def _row(self, passkey):
        return self.store.one("SELECT * FROM wallets WHERE passkey=?", passkey)

    def at(self, address):
        return self.store.one("SELECT * FROM wallets WHERE address=?", address)

    def _settled(self, passkey):
        """The wallet's record. After a crash, first learns from the ledger whether the wallet was made."""
        wallet = self._row(passkey)
        if wallet and not wallet["address"]:
            outcome = self.ledger.outcome(Prepared(wallet["tx"], "", wallet["valid_until"]))
            if outcome == "done":
                made = self.ledger.receipt(wallet["tx"])
                address = scval.from_address(made.value).address
                self.store.run("UPDATE wallets SET address=?, ledger=? WHERE passkey=?", address, made.ledger, passkey)
                self.service.note_fee("wallet", wallet["tx"], address)
            elif outcome != "unknown":  # the network never made it, so the link may try again
                with self.store.change() as db:
                    db.execute("UPDATE invites SET passkey=NULL WHERE passkey=?", (passkey,))
                    db.execute("DELETE FROM wallets WHERE passkey=?", (passkey,))
            wallet = self._row(passkey)
        return wallet

    def skip_backup(self, token):
        invite, supplier = self.service.invited(token)
        self.store.run("UPDATE wallets SET skipped_backup=1 WHERE passkey=?", invite["passkey"])
        self.store.note(f"supplier {supplier['name']}", "chose a wallet without a backup")

    # ---- Paying the fee ----

    def pay_fee(self, func, auth, token=None):
        """Sends a call that the supplier signed, if it is on the short list. Returns the transaction."""
        try:
            func, entries = passkeys.read_call(func, auth)
        except ValueError:
            raise Problem("This request is not readable.") from None
        company = self.ledger.company_addresses()
        if any(passkeys.signer_of(entry) in company | {None} for entry in entries):
            raise Problem("A supplier's request cannot use the company's keys.")
        if token and not self._settled(self.service.invited(token)[0]["passkey"]):
            return self._create(token, func, entries)
        wallet, what = self._allowed(func, company)
        used = self.store.one("SELECT COUNT(*) AS n FROM fees WHERE wallet=? AND at>?", wallet, time.time() - DAY)["n"]
        if used >= MAX_CALLS:
            raise Problem("This wallet has used its free calls for today.")
        return self._send(func, entries, what, wallet)

    def _allowed(self, func, company):
        contract, name, arguments = passkeys.called(func) or ("", "", [])
        if self.at(contract):  # the wallet changes its own settings
            if company & set().union(*map(passkeys.addresses_in, arguments)):
                raise Problem("The company must never be able to open a supplier's wallet.")
            return contract, "backup"
        if contract == self.ledger.state["token"] and name == "transfer" and arguments:
            owner = min(passkeys.addresses_in(arguments[0]), default="")
            if self.at(owner):
                return owner, "spend"
        raise Problem("The company does not pay for this call.")

    def _create(self, token, func, entries):
        """The one wallet a private link may make. Written down before it is sent, so a crash cannot lose it."""
        invite, _ = self.service.invited(token)
        passkey = passkeys.new_wallet_passkey(func)
        if not passkey:
            raise Problem(
                "Only one new wallet of the known kind is paid for, with the supplier's passkey as its only key."
            )

        def write_down(prepared):
            with self.store.change() as db:
                if not db.execute(
                    "UPDATE invites SET passkey=? WHERE token=? AND passkey IS NULL AND used=0",
                    (passkey, invite["token"]),
                ).rowcount:
                    raise Problem("This link has already made its wallet.")
                db.execute(
                    "INSERT INTO wallets(passkey, supplier_id, tx, valid_until) VALUES(?,?,?,?)",
                    (passkey, invite["supplier_id"], prepared.tx, prepared.valid_until),
                )

        tx = self._send(func, entries, "", "", write_down)
        self.service._ledger(self._settled, passkey)
        return tx

    def _send(self, func, entries, what, wallet, before=lambda prepared: None):
        try:
            with self.service.sending:
                prepared = self.ledger.prepare_sponsored(func, entries)
                before(prepared)
                return self.service._send_and_wait(prepared=prepared, what=what, wallet=wallet)
        except LedgerRefused as refusal:
            raise Problem(f"Not done: {refusal}.") from refusal
