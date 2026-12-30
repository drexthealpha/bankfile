"""The payout contract in a few lines of Python, on Stellar testnet. ../client/README.md has the example.

People are given as `stellar_sdk.Keypair`, so this is for scripts and tests. In a real service people sign in their own
wallet; bankfile_client.py shows every step on its own.
"""

import re
import time
from dataclasses import dataclass

import bankfile_client as bf
from stellar_sdk import Asset, Keypair, scval

HOUR = 3600
# Errors of the token contract while paying. Their numbers overlap with ours, and in `pay` these can only be the token's.
TOKEN_ERRORS = {
    6: "PayeeAccountMissing",
    10: "NotEnoughMoneyInTheContract",
    11: "PayeeMayNotHoldThisToken",
    13: "PayeeHasNoTrustline",
}


class Refused(bf.Refused):
    """The contract said no. `name` is the error in INTERFACE.md, or the token's."""

    def __init__(self, name, detail=""):
        super().__init__(f"{name}: {detail}" if detail else name)
        self.name = name


@dataclass(frozen=True)
class Plan:
    """A list of payments, sealed. Everyone approves exactly this."""

    root: bytes
    lines: list
    total: int
    expires: int


def _address(who):
    return scval.to_address(who if isinstance(who, str) else who.public_key)


class Payouts:
    """One company's payout contract. `salt` is 32 secret bytes: keep them for ever, with others a paid key looks new."""

    def __init__(self, contract: str, company: str, salt: bytes, sender: Keypair, net=None):
        if len(salt) != 32:
            raise ValueError("salt must be 32 bytes")
        self.contract, self.company, self.salt, self.sender, self.net = (
            contract,
            company,
            salt,
            sender,
            net or bf.Testnet(),
        )

    @classmethod
    def create(
        cls,
        wasm: bytes,
        company: str,
        salt: bytes,
        sender: Keypair,
        approvers,
        token: str = "",
        alone: int = 0,
        wait: int = HOUR,
        window: int = 24 * HOUR,
    ):
        """Puts a new contract on testnet. `token` is a token contract, test lumens when empty. `alone` is how much one
        person may approve within `window` seconds; 0 means always two people."""
        net = bf.Testnet()
        token = token or Asset.native().contract_id(bf.PASSPHRASE)
        _, contract, _ = net.deploy(
            sender,
            wasm,
            [
                scval.to_vec([net.person(a) for a in approvers]),
                _address(token),
                scval.to_int128(alone),
                scval.to_uint64(wait),
                scval.to_uint64(window),
            ],
        )
        return cls(contract, company, salt, sender, net)

    # ---- Asking ----

    def view(self, function, *args):
        return self.net.view(self.sender, self.contract, function, list(args))

    @property
    def token(self) -> str:
        return self.view("config")["token"].address

    def balance(self) -> int:
        """What the contract holds, in the token's smallest units."""
        return self.net.view(self.sender, self.token, "balance", [_address(self.contract)])

    def paid(self, payee: str, reference: str) -> bool:
        return self.view("paid", scval.to_bytes(self._key(payee, reference)))["count"] > 0

    # ---- Doing. Each returns the transaction's id and raises Refused when the contract says no ----

    def fund(self, amount: int, giver: Keypair) -> str:
        return self.net.call(
            giver, self.token, "transfer", [_address(giver), _address(self.contract), scval.to_int128(amount)]
        )[0]

    def allow_set_aside(self, payee: str, amount: int, *approvers) -> str:
        """Lets this payee pay others with its approved lines, up to `amount` in all. Two approvers must say the same."""
        what = scval.to_bytes(self._payee(payee)), scval.to_int128(amount)
        return [self._call(who, "allow_set_aside", *what, _address(who)) for who in approvers][-1]

    def link(self, payee: str, person: Keypair, by: Keypair) -> str:
        """Ties the name you use for a payee to that person's address. `by` vouches for the payee with a code, the payee
        signs with that code, and `by` alone cannot pay this payee."""
        code, about = Keypair.random(), self._payee(payee)
        self._call(by, "vouch", scval.to_bytes(about), scval.to_bytes(code.raw_public_key()), _address(by))
        said = code.sign(bf.code_message(self.contract, about, person.public_key))
        return self._call(person, "link_payee", scval.to_bytes(about), _address(person), scval.to_bytes(said))

    def plan(self, payments, hours: int = 24) -> Plan:
        """`payments` are (payee, reference, amount in smallest units). `reference` is a list when one payment covers
        several invoices: give each its own, a joined text would count as one new invoice."""
        lines, addresses = [], {}
        for payee, references, amount in payments:
            references = [references] if isinstance(references, str) else list(references)
            to = self.view("payee", scval.to_bytes(self._payee(payee)))
            if to is None:
                raise Refused("NotLinked", payee)
            addresses[self._payee(payee)] = to.address
            lines.append(
                {
                    "keys": [self._key(payee, r) for r in references],
                    "seq": 1,
                    "payee_hash": self._payee(payee),
                    "amount": amount,
                }
            )
        root, sealed = bf.seal(lines, addresses, self.token)
        return Plan(root, sealed, sum(line["amount"] for line in lines), int(time.time()) + hours * HOUR)

    def approve(self, plan: Plan, who: Keypair) -> str:
        return self._call(
            who,
            "approve",
            scval.to_bytes(plan.root),
            scval.to_int128(plan.total),
            scval.to_uint32(len(plan.lines)),
            scval.to_uint64(plan.expires),
            _address(who),
            scval.to_vec([]),
        )

    def pay(self, plan: Plan) -> str:
        """Pays every line or none, in one transaction: at most 25 lines."""
        return self._call(
            self.sender,
            "pay",
            scval.to_bytes(plan.root),
            scval.to_vec([bf.line_value(x) for x in plan.lines]),
            errors=TOKEN_ERRORS,
        )

    # ---- Inside ----

    def _payee(self, payee):
        return bf.payee_hash(self.salt, self.company, payee)

    def _key(self, payee, reference):
        key = bf.payment_key(self.salt, self.company, payee, reference)
        if key == bf.NO_REFERENCE:
            raise Refused("NoReference", f"{payee} {reference!r}")
        return key

    def _call(self, who, function, *args, cosigners=None, errors=()):
        try:
            return self.net.call(who, self.contract, function, list(args), cosigners)[0]
        except bf.Refused as e:
            found = re.search(r"HostError: Error\(Contract, #(\d+)\)", str(e))
            if not found:
                raise
            number = int(found[1])
            raise Refused(errors[number] if number in errors else bf.ERRORS[number - 1]) from e
