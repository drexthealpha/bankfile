"""A test company on testnet: a contract, its approvers and its suppliers. The scripts in this folder share it.

New keys are made for each run, kept in memory, and never printed or saved.
"""

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bankfile_client as bf
from stellar_sdk import Asset, Keypair, scval
from stellar_sdk.soroban_rpc import GetTransactionStatus

USDC = Asset("USDC", "GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5")  # Circle's test USDC
UNIT = 10_000_000
NAME = "Test Company"
WASM = Path(__file__).resolve().parent.parent / "wasm"


def address(who):
    return scval.to_address(who if isinstance(who, str) else who.public_key)


def optional(who):
    return scval.to_void() if who is None else address(who)


class Company:
    def __init__(self, approvers, suppliers, limit, wait, window, funds):
        """Makes the accounts, deploys the contract, gives it `funds` and links every supplier."""
        self.net = bf.Testnet()
        self.rows, self.vouching = [], threading.Lock()
        self.salt = os.urandom(32)
        self.wasm = (WASM / "bankfile.wasm").read_bytes()
        self.approvers = [Keypair.random() for _ in range(approvers)]
        self.suppliers = [Keypair.random() for _ in range(suppliers)]
        self.runner = Keypair.random()  # sends what needs no approver, like the server
        self.net.fund(self.runner, *self.approvers)
        for i in range(0, suppliers, 15):
            group = self.suppliers[i : i + 15]
            builder = self.net.builder(self.runner)
            for s in group:
                builder.append_create_account_op(s.public_key, "60").append_change_trust_op(USDC, source=s.public_key)
            self.net.classic(builder, self.runner, *group)
        builder = self.net.builder(self.runner).append_change_trust_op(USDC)
        builder.append_path_payment_strict_receive_op(
            self.runner.public_key, Asset.native(), "1500", USDC, str(funds), []
        )
        self.note(
            f"swapped free lumens for {funds} of Circle's test USDC", True, self.net.classic(builder, self.runner)
        )

        self.token = USDC.contract_id(bf.PASSPHRASE)
        self.setup = [
            scval.to_vec([self.net.person(a) for a in self.approvers]),
            address(self.token),
            scval.to_int128(limit),
            scval.to_uint64(wait),
            scval.to_uint64(window),
        ]
        tx, self.contract, fees = self.net.deploy(self.runner, self.wasm, self.setup)
        self.note(
            "deployed",
            True,
            tx,
            contract=self.contract,
            token=self.token,
            wasm_bytes=len(self.wasm),
            wasm_hash=bf.hashlib.sha256(self.wasm).hexdigest(),
            upload_and_create_xlm=fees,
        )
        tx, _ = self.net.call(
            self.runner,
            self.token,
            "transfer",
            [address(self.runner), address(self.contract), scval.to_int128(funds * UNIT)],
        )
        self.note(f"company put {funds} test USDC in the contract", True, tx)
        self.ids = [self.payee_id(f"S{i}") for i in range(suppliers)]
        for supplier in {0, 5} & {*range(suppliers)}:
            for who in self.approvers[:2]:
                tx, _ = self.call(who, "allow_set_aside", *self.limit_of(supplier, funds * UNIT), address(who))
            self.note("two approvers let a supplier pay with its bills", True, tx)
        self.addresses = {h: s.public_key for h, s in zip(self.ids, self.suppliers)}
        with ThreadPoolExecutor(5) as pool:
            linked = list(pool.map(self.link, self.ids, self.suppliers))
        self.note(
            f"let {suppliers} suppliers in, each with a code from who vouched and the supplier's own signature",
            True,
            linked[0][0],
            fee_xlm=bf.fee_xlm(linked[0][1]),
        )

    # ---- Results ----

    def note(self, case, good, tx="", **more):
        self.rows.append({"case": case, "ok": bool(good), "tx": tx, **more})
        print("PASS" if good else "FAIL", case, tx, more or "", flush=True)

    def finish(self):
        """Writes the results to the file named on the command line. Exits with an error if a case failed."""
        bad = [r["case"] for r in self.rows if not r["ok"]]
        print(f"{len(self.rows) - len(bad)} of {len(self.rows)} passed", bad)
        result = {"contract": self.contract, "token": self.token, "rows": self.rows}
        Path(sys.argv[1]).write_text(json.dumps(result, indent=1))
        sys.exit(bool(bad))

    # ---- Reading ----

    def view(self, name, *args):
        return self.net.view(self.runner, self.contract, name, list(args))

    def balance(self, who):
        return self.net.view(self.runner, self.token, "balance", [address(who)])

    def time(self):
        return self.net.ask(self.net.rpc.get_latest_ledger).close_time

    def wait_until(self, when):
        while self.time() < when:
            time.sleep(2)

    # ---- Calls that should work ----

    def call(self, who, function, *args, cosigners=None):
        return self.net.call(who, self.contract, function, list(args), cosigners)

    def limit_of(self, supplier, most):
        return scval.to_bytes(self.ids[supplier]), scval.to_int128(most)

    def payee_id(self, supplier):
        return bf.payee_hash(self.salt, NAME, supplier)

    def link(self, payee, supplier):
        with self.vouching:  # one account sends one transaction at a time
            code = self.vouch(payee, self.approvers[-1])  # who vouches for a supplier cannot approve its payments alone
        return self.call(supplier, "link_payee", *self.link_args(code, payee, supplier.public_key))

    def vouch(self, payee, by):
        """`by` ordered from this supplier. Returns the code that goes to the supplier."""
        code = Keypair.random()
        self.call(by, "vouch", scval.to_bytes(payee), scval.to_bytes(code.raw_public_key()), address(by))
        return code

    def link_args(self, code, payee, at):
        said = code.sign(bf.code_message(self.contract, payee, at))
        return [scval.to_bytes(payee), address(at), scval.to_bytes(said)]

    def line(self, supplier, invoices, amount, seq=1):
        """`supplier` is an index or a payee hash. `invoices` is one reference or a list."""
        payee = self.ids[supplier] if isinstance(supplier, int) else supplier
        invoices = [invoices] if isinstance(invoices, str) else invoices
        return {
            "keys": [bf.payment_key(self.salt, NAME, payee.hex(), i) for i in invoices],
            "seq": seq,
            "payee_hash": payee,
            "amount": amount,
        }

    def seal(self, lines):
        return bf.seal(lines, self.addresses, self.token)

    @staticmethod
    def approve_args(root, total, count, expires, who):
        return [
            scval.to_bytes(root),
            scval.to_int128(total),
            scval.to_uint32(count),
            scval.to_uint64(expires),
            address(who),
            scval.to_vec([]),
        ]

    def approve(self, root, total, count, expires, who):
        said = self.approve_args(root, total, count, expires, who)
        try:
            return self.call(who, "approve", *said)
        except bf.Refused as e:  # the short window of this test ended between the simulation and the ledger
            if "EXCEEDED_LIMIT" not in str(e):
                raise
            return self.call(who, "approve", *said)

    def approve_again(self, root, who):
        """One more approval, with the numbers of the first."""
        batch = self.view("batch", scval.to_bytes(root))
        return self.approve(root, batch["total"], batch["count"], batch["expires"], who)

    def batch(self, lines, people=None, life=3600):
        """Seals the lines and has them approved, by the first two approvers unless `people` says otherwise."""
        root, sealed = self.seal(lines)
        expires = self.time() + life
        for who in people or self.approvers[:2]:
            self.approve(root, sum(l["amount"] for l in lines), len(lines), expires, who)
        return root, sealed

    @staticmethod
    def pay_args(root, lines):
        return [scval.to_bytes(root), scval.to_vec([bf.line_value(l) for l in lines])]

    def pay(self, root, lines):
        return self.call(self.runner, "pay", *self.pay_args(root, lines))

    # ---- Calls that should be refused ----

    def refuse(
        self,
        case,
        expected,
        function,
        args,
        source=None,
        root=None,
        lines=(),
        payees=(),
        change=None,
        writes_instance=False,
        auth=None,
        touches=(),
    ):
        """Puts a call on the ledger without simulating it, so that the ledger itself records the refusal. Checks the
        reason and that no money moved. `root`, `lines`, `payees` and `change` name the entries the call may touch,
        `touches` any others. `auth` replaces the sender's own signature."""
        source, contract = source or self.runner, self.contract
        write = [*touches, *(bf.data_key(contract, kind) for kind in ("Alone", "SetAside"))] + (
            [bf.data_key(contract, "Batch", root)] if root else []
        )
        for key in (k for l in lines for k in l["keys"]):
            write += [bf.data_key(contract, kind, key) for kind in ("Paid", "Repeat", "Assigned", "Offer")]
        for payee in {l["payee_hash"] for l in lines} | set(payees):
            write += [bf.data_key(contract, "Payee", payee), bf.data_key(contract, "Change", payee)]
            write += [bf.data_key(contract, kind, payee) for kind in ("Vouch", "AsideOf", "AsideVote")]
            write.append(bf.balance_key(self.token, USDC, self.addresses[payee]))
        if change:
            write += [
                bf.data_key(contract, "ApproverChange", bf.change_id(*change)),
                *(bf.data_key(contract, "Removed", who) for who in map(bf.who_in, change) if who),
            ]
        write = list({k.to_xdr(): k for k in write + [bf.balance_key(self.token, USDC, contract)]}.values())
        read = [bf.code_key(self.wasm), bf.instance_key(self.token)]
        (write if writes_instance else read).append(bf.instance_key(contract))
        if (
            auth is None and address(source) in args
        ):  # the sender's signature counts only for calls that name the sender
            said = args[:-1] if function == "approve" else args  # nobody signs for the lines that go with an approval
            if function == "pay_early":  # the person signs which invoice, how much and who
                said = [scval.to_bytes(lines[0]["keys"][0]), *args[2:]]
            auth = [bf.signed_by_source(contract, function, said)]
            if (page := self.net.page_keys.get(source.public_key)) and page is not source:
                until = self.net.ask(self.net.rpc.get_latest_ledger).sequence + 200
                entry, more = bf.signed_apart(page, contract, function, said, until)
                auth.append(entry)
                write += more
        before = self.balance(contract)
        builder = self.net.builder(source).append_invoke_contract_function_op(contract, function, args, auth)
        tx, result = self.net.send(builder.set_soroban_data(bf.soroban_data(read, write)).build(), source)
        reason = "ACCEPTED" if result.status == GetTransactionStatus.SUCCESS else bf.refusal(result)
        self.note(f"refused: {case}", reason == expected and self.balance(contract) == before, tx, reason=reason)

    def refuse_pay(self, case, expected, root, lines):
        self.refuse(case, expected, "pay", self.pay_args(root, lines), root=root, lines=lines)
