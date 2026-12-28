"""Setting up a company on the test network: free test lumens, the contract's code, the test token, the contract.

Weeks may pass between two starts. The network puts code to sleep that nobody used for some days, is emptied now and
then, and changes its storage prices. So nothing is assumed here: each start looks first, and says what it does."""

import hashlib
import math
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from stellar_sdk import Asset, Keypair, scval
from stellar_sdk import xdr as X
from stellar_sdk.exceptions import AccountNotFoundException

from . import LedgerDown, LedgerRefused
from .signatures import person
from .testnet import CIRCLE, FRIENDBOT, LEDGERS_PER_DAY, LUMEN, PASSPHRASE, UNITS_PER_CENT, lumens

OPENING_CENTS = 1_000_000
FREE = 9_990 * LUMEN  # what one new test account can pass on
MOST_ACCOUNTS = 10  # free accounts to collect from for one step, so 100000 lumens is the dearest step we take
SLEEP_SOON = LEDGERS_PER_DAY // 24  # code that has less than an hour left counts as asleep


class Opening:
    progress = ""  # what the set-up is doing or has done, in one plain line

    def is_open(self):
        return "start_ledger" in self.state

    def opening_cents(self):
        return self.state["opening_cents"]

    def own_asset(self):
        """What the account holds: the asset it was opened with, else the one asked for, else our own test euro."""
        code, issuer = (
            self.state.get("asset") or CIRCLE.get(self.wanted) or f"EUR:{self._key('test_token_issuer').public_key}"
        ).split(":")
        return Asset(code, issuer)

    def _say(self, text):
        self.progress = text
        print(text, flush=True)

    def get_ready(self):
        """The slow part, which needs no approver. Safe to call again: it continues where it stopped."""
        with self._opening:
            if "wasm_hash" in self.state:
                return
            sender, issuer = self._key("sender"), self._key("test_token_issuer")
            list(self._pool.map(self._fund, (sender.public_key, issuer.public_key)))
            asset = self.own_asset()
            token = asset.contract_id(PASSPHRASE)
            code = self._pool.submit(self._put_code, sender)  # other accounts, so all can go at the same time
            receiver = self._pool.submit(self.open_receiver)
            if "token" not in self.state:
                if asset.issuer == issuer.public_key:  # Circle's coins have their contract on the network already
                    self._run(issuer, lambda b: b.append_create_stellar_asset_contract_from_asset_op(asset))
                self._save(token=token, asset=f"{asset.code}:{asset.issuer}")
            receiver.result()
            self._save(wasm_hash=code.result())

    def open_account(self, people, limit_cents):
        """Make the company's contract and fill it with test money. Each step is saved, so a stopped run can continue."""
        if self.is_open():
            raise LedgerRefused("the account is already open")
        list(
            self._pool.map(self._fund, {*people, *people.values()})
        )  # the ledger checks signatures only for accounts that exist
        self.get_ready()
        sender, issuer, token = self._key("sender"), self._key("test_token_issuer"), self.state["token"]
        if "contract" not in self.state:
            arguments = [
                scval.to_vec([person(address, page) for address, page in people.items()]),
                scval.to_address(token),
                scval.to_int128(limit_cents * UNITS_PER_CENT),
                scval.to_uint64(self.change_wait),
                scval.to_uint64(self.window),
            ]
            result = self._run(
                sender, lambda b: b.append_create_contract_op(self.state["wasm_hash"], sender.public_key, arguments)
            )
            self._save(contract=scval.from_address(result).address)
        if not self.balance() and self.own_asset().issuer == issuer.public_key:  # others' money comes from a payment
            self._run(
                issuer,
                lambda b: b.append_invoke_contract_function_op(
                    token,
                    "transfer",
                    [
                        scval.to_address(issuer.public_key),
                        scval.to_address(self.state["contract"]),
                        scval.to_int128(OPENING_CENTS * UNITS_PER_CENT),
                    ],
                ),
            )
        self._save(opening_cents=self.balance(), start_ledger=self.latest_ledger() + 1)

    # ---- the contract's code ----

    def code_state(self, digest):
        """'live', 'asleep' (archived by the network, can be woken) or 'missing'."""
        key = X.LedgerKey(X.LedgerEntryType.CONTRACT_CODE, contract_code=X.LedgerKeyContractCode(X.Hash(digest)))
        found = self._call(self.rpc.get_ledger_entries, [key])
        if not found.entries:
            return "missing"
        return "live" if (found.entries[0].live_until_ledger or 0) > found.latest_ledger + SLEEP_SOON else "asleep"

    def _put_code(self, sender):
        """Makes sure that the contract's code is on the network and awake. Returns its hash."""
        code = self.wasm.read_bytes()
        digest = hashlib.sha256(code).digest()
        state = self.code_state(digest)
        if state == "live":
            self._say("The contract's code is on the test network already, so it is used as it is.")
            return digest.hex()
        what = (
            "The network put the contract's code to sleep because nobody used it. Waking it up"
            if state == "asleep"
            else "The contract's code is not on the test network. Uploading it"
        )
        prepared = self._run(
            sender,
            lambda b: b.append_upload_contract_wasm_op(code),
            result=False,  # also wakes sleeping code
            tell=lambda fee: self._say(f"{what}. Today's price is at most {lumens(fee)} free test lumens..."),
        )
        self._say(f"{what}: done, for {lumens(self.charged(prepared.tx) or prepared.fee)} free test lumens.")
        return digest.hex()

    # ---- test lumens ----

    def _fund(self, address):
        """Free test lumens for a new testnet account. A fingerprint wallet is a contract and needs none."""
        if address.startswith("C"):
            return
        try:
            self._account(address)
        except AccountNotFoundException:
            response = self._call(requests.get, FRIENDBOT, params={"addr": address}, timeout=60)
            if response.status_code != 200:
                raise LedgerDown("The service that gives free test lumens (friendbot) did not answer.") from None

    def top_up(self, address, stroops):
        """Collects at least this much for an account. One new account gets 10000 free test lumens, so for more, several
        are made and emptied into this one. This works only on the test network; anywhere else a person must pay."""
        count = max(1, math.ceil(stroops / FREE))
        if count > MOST_ACCOUNTS:
            raise LedgerDown(
                f"Storage on the test network is too dear today. This step needs {lumens(stroops)} more test lumens, and this "
                f"server collects at most {MOST_ACCOUNTS * 10_000}. Nothing was paid. Try again another day."
            )
        self._say(f"The server's fee account is low. Getting {count * 10_000} more free test lumens.")
        with ThreadPoolExecutor(count) as helpers:
            list(helpers.map(self._pass_on, [address] * count))

    def _pass_on(self, address):
        helper = Keypair.random()
        self._fund(helper.public_key)
        self._run(helper, lambda b: b.append_account_merge_op(address), result=False, contract=False)

    def _run(self, key, build, result=True, contract=True, tell=None):
        """Send one set-up transaction and wait for it. Returns its result value, or what was sent.
        `tell` hears the most it can cost, in stroops, before anything is paid."""
        prepared = self._confirmed(self._sign(key, build, tell=tell) if contract else self._sign_plain(key, build))
        return self.receipt(prepared.tx).value if result else prepared

    def _confirmed(self, prepared):
        """Send and wait until the ledger has it."""
        self.send(prepared)
        while (outcome := self.outcome(prepared)) == "unknown":
            time.sleep(1)
        if outcome != "done":
            raise LedgerDown("A step was not confirmed. Try again; it continues where it stopped.")
        return prepared
