"""The contract and the practice ledger follow the same payment rules.

40 companies do 90 random things each. The practice ledger's answers stand in contract/src/test/same_rules.txt, and
contract/src/test/same_rules.rs does the same things with the contract and wants the same answers. After a change of a
rule in one place: `python server/tests/test_same_rules.py`, then `cargo test`, which names the first difference."""

import random
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parents[1]))

from stellar_sdk import Keypair

from bankfile.ledger import LedgerRefused, PayLine, merkle, practice

FILE = Path(__file__).parents[2] / "contract/src/test/same_rules.txt"
START = 1_800_000_000
CODE = Keypair.from_raw_ed25519_seed(bytes([77]) * 32)


def _address(n):
    return Keypair.from_raw_ed25519_seed(bytes([n]) * 32).public_key


def _hash(n):
    return bytes([n]) * 32


class Company:
    """One company on the practice ledger. Every argument is a number: 0 to 5 are people, 6 to 10 suppliers' addresses, 11 and 12 who get parts of bills."""

    def __init__(self, path, clock, money):
        self.clock = clock
        clock.now = START
        self.keys = [_address(n + 1) for n in range(13)]
        self.pages = [_address(n + 101) for n in range(5)] + [self.keys[5]]  # person 5 has no wallet
        self.ledger = practice.PracticeLedger(path)
        self.money = money
        self.ledger.deposit = lambda cents, give=self.ledger.deposit: give(money)  # it opens with this much
        self.ledger.open_account({self.keys[n]: self.pages[n] for n in (0, 1, 2)}, 1000)
        for address in self.keys:
            self.ledger._do_accept_token(None, "", address)
        self.batches = []
        self.steps = 0

    def do(self, action, signers, **args):
        self.steps += 1
        operation = {"action": action, "args": args, "signers": signers, "nonce": self.steps}
        self.ledger._apply(self.ledger._prepared(operation))

    def by(self, n):
        return [self.pages[n], self.keys[n]]

    def change(self, remove, add):
        old = self.keys[remove] if remove >= 0 else ""
        return (
            {"remove": old, "add": self.keys[add], "page": self.pages[add]}
            if add >= 0
            else {"remove": old, "add": "", "page": ""}
        )

    def wait(self, seconds):
        self.clock.now += seconds

    def vouch(self, supplier, by):
        self.do("vouch", self.by(by), payee=_hash(supplier).hex(), code=CODE.raw_public_key().hex())

    def link(self, supplier, address):
        said = merkle.code_message(practice.TOKEN, _hash(supplier), self.keys[address])
        args = {"payee": _hash(supplier).hex(), "address": self.keys[address], "code": CODE.sign(said).hex()}
        self.do("link", [self.keys[address]], **args)

    def move(self, supplier, new):
        old = self.ledger.payee(_hash(supplier))
        self.do("request_change", [old], payee=_hash(supplier).hex(), new=self.keys[new])

    def moved(self, supplier):
        self.do("apply_change", [], payee=_hash(supplier).hex())

    def stay(self, supplier, by):
        self.do("cancel_change", self.by(by), payee=_hash(supplier).hex())

    def ask(self, remove, add, by):
        self.do("approver_request", self.by(by), **self.change(remove, add))

    def veto(self, remove, add, by):
        self.do("approver_cancel", self.by(by), **self.change(remove, add))

    def replace(self, remove, add):
        change = self.change(remove, add)
        self.do("approver_apply", sorted({change["add"], change["page"]} - {""}), **change)

    def approve(self, batch, by):
        lines, expires = self.batches[batch]
        total = sum(line.cents for line in lines)
        root = self.ledger.batch_root(lines).hex()
        self.do("approve", self.by(by), root=root, total=total, count=len(lines), expires=expires)

    def cancel(self, batch, by):
        self.do("cancel", self.by(by), root=self.ledger.batch_root(self.batches[batch][0]).hex())

    def pay(self, batch):
        lines = self.ledger._rows(self.batches[batch][0])
        self.do("pay", [], root=self.ledger.batch_root(self.batches[batch][0]).hex(), lines=lines, batch=lines)

    def promise(self, batch, cents):
        """The same, and it may wait for the money."""
        self.pass_on(batch, cents, "assign_waiting")

    def pass_on(self, batch, cents, action="assign"):
        """The supplier of the first line pays with a part of it, or all."""
        lines = self.batches[batch][0]
        root, first = self.ledger.batch_root(lines).hex(), lines[0]
        args = {"lines": self.ledger._rows([first]), "batch": self.ledger._rows(lines), "address": self.keys[11]}
        self.do(action, [self.ledger.payee(first.payee)], root=root, cents=cents, **args)

    def earn(self, cents):
        self.earned = getattr(self, "earned", 0) + cents
        self.ledger.db.execute(
            "UPDATE received SET units=? WHERE id=1", ((self.money + self.earned) * merkle.UNITS_PER_CENT,)
        )

    def lock(self, batch):
        args = self._of_first(batch)
        del args["key"]
        self.do("lock", [], **args)

    def _of_first(self, batch):
        lines = self.batches[batch][0]
        root, rows = self.ledger.batch_root(lines).hex(), self.ledger._rows(lines)
        return {"root": root, "lines": rows[:1], "batch": rows, "key": lines[0].keys[0].hex()}

    def offer(self, batch, cents):
        """The supplier of the first line takes less for it now."""
        supplier = self.ledger.payee(self.batches[batch][0][0].payee)
        self.do("offer", [supplier], cents=cents, **self._of_first(batch))

    def early(self, batch, cents, by):
        self.do("early", self.by(by), cents=cents, **self._of_first(batch))

    def allow(self, supplier, cents, by):
        self.do("allow", self.by(by), payee=_hash(supplier).hex(), cents=cents)

    def hand_on(self, batch, owner, to, cents):
        """Who has a part of the first bill pays with it."""
        keys = [key.hex() for key in self.batches[batch][0][0].keys]
        self.do("pass_on", [self.keys[owner]], keys=keys, address=self.keys[to], cents=cents)

    def pay_part(self, batch, to):
        self.do("pay_part", [], keys=[key.hex() for key in self.batches[batch][0][0].keys], address=self.keys[to])

    def repeat(self, invoice, seq, cents, supplier, by):
        args = {"key": _hash(invoice).hex(), "seq": seq, "cents": cents, "payee": _hash(supplier).hex()}
        self.do("repeat", self.by(by), **args)

    def pause(self, by):
        self.do("pause", self.by(by))

    def resume(self, by):
        self.do("resume", self.by(by))


class Story:
    """90 random steps, as lines of text: what is done, + or - for the answer, and what one person may still approve."""

    def __init__(self, company, seed):
        self.company, self.luck, self.told = company, random.Random(seed), [f"company {company.money}"]

    def pick(self, *of):
        return of[int(self.luck.random() * len(of))]

    def often(self, share):
        return self.luck.random() < share

    def person(self):
        """Most often somebody who may approve now."""
        may = [self.company.keys.index(address) for address in self.company.ledger.approvers()]
        return self.pick(0, 1, 2, 3, 4, 5) if self.often(0.2) else self.pick(*may)

    def step(self, name, *numbers):
        try:
            getattr(self.company, name)(*numbers)
            answer = "+"
        except LedgerRefused:
            answer = "-"
        numbers = " ".join(map(str, numbers))
        self.told.append(f"{name} {numbers} {answer} {self.company.ledger.left_for_one()}")
        return answer == "+"

    def last_seq(self, invoice):
        return self.company.ledger.paid(_hash(invoice)).last_seq

    def line(self, invoices, seq, supplier, cents):
        address = self.company.ledger.payee(_hash(supplier)) or self.company.keys[6]
        due = self.company.clock.now + self.pick(60, 600) if self.often(0.15) else 0
        return PayLine(tuple(map(_hash, invoices)), seq, _hash(supplier), cents, address, due)

    def batch(self, lines, seconds):
        for x in lines:
            keys = "+".join(str(key[0]) for key in x.keys)
            address = self.company.keys.index(x.address)
            self.told.append(f"line {keys} {x.seq} {x.payee[0]} {x.cents} {address} {x.due}")
        expires = self.company.clock.now + seconds
        self.company.batches.append((lines, expires))
        self.told.append(f"batch {expires}")
        return len(self.company.batches) - 1

    def any_line(self):
        first = 1 + int(self.luck.random() * 9)
        invoices = [first, first + 1] if self.often(0.15) else [first]
        seq = self.pick(1, self.last_seq(first) + 1, 2) if self.often(0.4) else 1
        return self.line(invoices, seq, self.pick(1, 1, 2, 2, 3), self.pick(100, 300, 700, 1000, 1500))

    def paying(self):
        old = len(self.company.batches)
        if old and self.often(0.3):
            batch = int(self.luck.random() * old)
        else:
            batch = self.batch([self.any_line() for _ in range(self.pick(1, 1, 2))], self.pick(60, 3600, 3600))
        for _ in range(self.pick(1, 1, 2, 3)):
            self.step("approve", batch, self.person())
        if self.often(0.1):
            self.step("cancel", batch, self.person())
        while self.often(0.3):
            whole = self.company.batches[batch][0][0].cents
            self.step("pass_on", batch, self.pick(whole, whole, whole // 2, whole // 3, whole + 1, 0))
            if self.often(0.4):
                self.step(
                    "hand_on",
                    batch,
                    self.pick(11, 11, 12),
                    self.pick(12, 12, 11),
                    self.pick(whole // 2, whole // 3, whole),
                )
            if self.often(0.3):
                self.step("pay_part", batch, self.pick(11, 12))
        if self.often(0.1):
            self.step("cancel", batch, self.person())
            self.step("approve", batch, self.person())
        if self.often(0.15):  # a bill that was passed on is still paid after this, the others are not
            self.pick(self.moving, self.people)()
        if self.often(0.1):
            self.step("wait", 60)
        self.step("pay", batch)

    def chaining(self):
        """A new bill that pays others all the way down, and one of them alone."""
        invoices = [20 + len(self.company.batches)] + ([100 + len(self.company.batches)] if self.often(0.3) else [])
        whole = self.pick(100, 300, 700, 4000, 4000)  # the last ones wait for a customer when money is short
        batch = self.batch([self.line(invoices, 1, self.pick(1, 2), whole)], 3600)
        for who in self.company.ledger.approvers()[:2]:
            self.step("approve", batch, self.company.keys.index(who))
        for _ in range(self.pick(1, 2)):
            how = self.pick("pass_on", "promise", "promise")
            self.step(how, batch, whole if whole == 4000 else self.pick(whole // 2, whole // 3, whole))
        if self.often(0.1):
            self.step("cancel", batch, self.person())
        if self.often(0.2):  # the parts that wait do not come back with a new approval
            self.again(batch)
        for owner, to in ((11, 12), (self.pick(11, 12), self.pick(11, 12))):
            self.step("hand_on", batch, owner, to, self.pick(whole // 2, whole // 3, whole // 6))
        if whole == 4000 or self.often(0.1):
            self.step("earn", self.pick(100, whole, whole))
        self.step("lock", batch)
        if self.often(0.3):
            self.step("pause", self.person())
        if self.often(0.4):
            self.step("wait", self.pick(600, 7 * 86_400))
        for _ in range(self.pick(1, 2)):
            self.step("pay_part", batch, self.pick(11, 12))
        self.step("resume", self.person())
        self.step("resume", self.person())
        if self.often(0.7):
            self.step("pay", batch)

    def hurrying(self):
        """A supplier offers to take a bill now. Often the approval ends, and the same invoice is approved again."""
        invoices = [60 + len(self.company.batches)]
        supplier, whole = self.pick(1, 2), self.pick(700, 1500, 9000)
        batch = self.batch([self.line(invoices, 1, supplier, whole)], 3600)
        people = [self.company.keys.index(who) for who in self.company.ledger.approvers()]
        for who in people[:2]:
            self.step("approve", batch, who)
        said = self.pick(whole, whole, whole // 2, whole + 1, 0)
        self.step("offer", batch, said)
        if self.often(0.3):
            self.step("pass_on", batch, self.pick(whole, whole // 3, whole // 30))
        if self.often(0.6):
            self.step("cancel", batch, self.person())
            again = self.batch([self.line(invoices, 1, supplier, self.pick(whole, 100, 300))], 3600)
            self.step("approve", again, self.pick(*people))
            self.step("early", again, said, self.person())
            if self.often(0.4):
                self.step("offer", again, self.pick(said, 100, 90))
                self.step("early", again, self.pick(said, 100, 90), self.person())
        elif self.often(0.3):  # the same list, approved again: the old offer is worth nothing
            self.again(batch)
        if self.often(0.2):
            self.step("offer", batch, whole // 3)
        self.step("early", batch, said, self.person())
        self.step("pay", batch)

    def again(self, batch):
        """An approver cancels, and then two approve the same list once more."""
        people = [self.company.keys.index(who) for who in self.company.ledger.approvers()]
        self.step("cancel", batch, people[0])
        for who in people[:2]:
            self.step("approve", batch, who)

    def repeating(self):
        used = [n for n in range(1, 11) if self.last_seq(n)] or [1]
        invoice, supplier, cents = self.pick(*used), self.pick(1, 2), self.pick(100, 300, 700)
        seq = self.last_seq(invoice) + self.pick(0, 1, 1, 1)
        if not self.step("repeat", invoice, seq, cents, supplier, self.person()):
            return
        if self.often(0.2):  # who allowed it may leave before it is used
            self.step("ask", 1, -1, 0)
            self.step("ask", 1, -1, 2)
            self.step("wait", 60)
            self.step("replace", 1, -1)
        batch = self.batch([self.line([invoice], seq, supplier, cents)], 3600)
        for _ in range(self.pick(1, 2, 3)):
            self.step("approve", batch, self.person())
        self.step("pay", batch)

    def moving(self):
        supplier = self.pick(1, 2, 3)
        if self.company.ledger.payee(_hash(supplier)) and self.often(0.5):
            self.step("move", supplier, self.pick(6, 7, 8, 9))
        else:
            by = self.person()
            self.step("vouch", supplier, by)
            self.step("link", supplier, self.pick(6, 7, 8, 9, 10, by))
        if self.often(0.3):
            self.step("stay", supplier, self.person())
        self.step("wait", self.pick(1, 60))
        self.step("moved", supplier)

    def people(self):
        remove, add = self.pick(-1, 0, 1, 2, 3), self.pick(-1, 3, 4, 5, 1)
        for _ in range(self.pick(2, 2, 3)):
            self.step("ask", remove, add, self.person())
        if self.often(0.2):
            self.step("veto", remove, add, self.person())
        self.step("wait", self.pick(1, 60, 60))
        self.step("replace", remove, add)

    def allowing(self):
        for cents in (self.pick(0, 500, 5000), self.pick(500, 5000)):
            self.step("allow", self.pick(1, 1, 2), cents, self.person())

    def stopping(self):
        self.step(self.pick("pause", "resume"), self.person())
        if self.often(0.4):
            self.step("wait", 7 * 86_400)
        if old := len(self.company.batches):
            self.step("pay_part", int(self.luck.random() * old), self.pick(11, 12))
        self.paying()
        self.step("resume", self.person())
        self.step("resume", self.person())

    def waiting(self):
        self.step("wait", self.pick(1, 60, 3600, 86_399, 86_400))

    def tell(self):
        for supplier in (1, 2):
            self.step("vouch", supplier, self.pick(0, 1, 2))
            self.step("link", supplier, 5 + supplier)
        for person in (0, 1, 0):  # the last one says it again
            for supplier in (1, 2):
                self.step("allow", supplier, 5000, person)
        while len(self.told) < 90:
            parts = (
                [self.paying] * 8
                + [self.repeating] * 3
                + [self.chaining] * 5
                + [self.hurrying] * 5
                + [self.moving] * 3
                + [self.people] * 3
                + [self.stopping, self.stopping, self.waiting, self.allowing]
            )
            self.pick(*parts)()
        for invoice in range(1, 11):
            paid = self.company.ledger.paid(_hash(invoice))
            self.told.append(f"paid {invoice} {paid.total} {paid.count} {paid.last_seq} {paid.joined}")
        for owner in (11, 12):
            self.told.append(f"owner {owner} {self.company.ledger.holds(self.company.keys[owner])}")
        self.told.append(f"aside {self.company.ledger.all_aside()}")
        return self.told


class Clock:
    """Stands still until it is moved."""

    now = START

    def time(self):
        return self.now


def answers(folder, clock):
    told = []
    for n in range(40):
        money = 1_000_000 if n % 2 else 3000  # half of them can run out of it
        told += Story(Company(Path(folder) / f"{n}.db", clock, money), n).tell()
    return "\n".join(told) + "\n"


def test_the_practice_ledger_gives_the_answers_that_the_contract_gave(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(practice, "time", clock)
    assert answers(tmp_path, clock) == FILE.read_text(), "Run this file, then `cargo test` in contract/."


if __name__ == "__main__":
    practice.time = Clock()
    with tempfile.TemporaryDirectory() as folder:
        FILE.write_text(answers(folder, practice.time))
