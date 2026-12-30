"""Runs the contract's rules on Stellar testnet with Circle's test USDC.

Usage: python run_testnet.py <result.json>     (needs stellar-sdk 17)

Every refusal skips simulation, so the ledger itself records the failure.
"""

import os
import time

import bankfile_client as bf
from company import UNIT, USDC, WASM, Company, address, optional
from stellar_sdk import Keypair, scval

LIMIT = 5 * UNIT
WAIT = 40  # seconds before a change of address or approvers is used
WINDOW = 150  # seconds over which the limit is counted
SUPPLIERS = 50

c = Company(approvers=3, suppliers=SUPPLIERS, limit=LIMIT, wait=WAIT, window=WINDOW, funds=42)
note, line, batch, pay, refuse, refuse_pay, balance, view = (
    c.note,
    c.line,
    c.batch,
    c.pay,
    c.refuse,
    c.refuse_pay,
    c.balance,
    c.view,
)
alice, bob, carol = c.approvers
suppliers, ids = c.suppliers, c.ids

owner = Keypair.random()
tx, wallet, _ = c.net.deploy(
    c.runner, (WASM / "test_wallet.wasm").read_bytes(), [scval.to_bytes(owner.raw_public_key())]
)
note("deployed the test contract wallet", True, tx, wallet=wallet)
wallet_id, unlinked_id = c.payee_id("WALLET"), c.payee_id("UNLINKED")
c.addresses |= {wallet_id: wallet, unlinked_id: suppliers[0].public_key}
code = c.vouch(wallet_id, alice)
tx, _ = c.call(alice, "link_payee", *c.link_args(code, wallet_id, wallet), cosigners={wallet: bf.sign_as_wallet(owner)})
note("linked a contract wallet with its own signature", view("payee", scval.to_bytes(wallet_id)).address == wallet, tx)

# ---- Rules 1 to 3 ----

first = line(0, "INV-1", UNIT)
root, sealed = batch([first, line(1, "INV-2", 2 * UNIT)])
note(
    "Python and the contract make the same line hash",
    view("line_hash", bf.line_value(sealed[0])) == bf.line_hash(first, c.addresses[ids[0]], c.token),
)
changed = {
    "changed amount": {"amount": UNIT + 1},
    "changed payee": {"payee_hash": ids[1]},
    "changed key": {"keys": [os.urandom(32)]},
}
for case, change in changed.items():
    refuse_pay(case, "LineNotInBatch", root, [{**sealed[0], **change}])
tx, _ = pay(root, sealed)
note("rule 1: batch paid", balance(suppliers[0]) == UNIT, tx)
refuse_pay("same batch sent again", "AlreadyPaid", root, sealed)
root, sealed = batch([line(0, "inv 1", 2 * UNIT)])
refuse_pay("remade file, same invoice, other amount", "AlreadyPaid", root, sealed)

again = line(0, "INV-1", UNIT // 2, seq=2)
root, sealed = batch([again])
refuse_pay("second payment without permission", "RepeatNotApproved", root, sealed)


def approve_repeat(who):
    return c.call(
        who,
        "approve_repeat",
        scval.to_bytes(again["keys"][0]),
        scval.to_uint32(2),
        scval.to_int128(again["amount"]),
        scval.to_bytes(again["payee_hash"]),
        address(who),
    )


approve_repeat(alice)
refuse_pay("second payment allowed by the batch approver", "RepeatNotApproved", root, sealed)
approve_repeat(bob)
tx, _ = pay(root, sealed)
paid = view("paid", scval.to_bytes(again["keys"][0]))
note(
    "rule 2: second payment allowed by a second person",
    paid == {"total": UNIT * 3 // 2, "count": 2, "last_seq": 2, "joined": 1},
    tx,
)

# ---- Lines that pay several invoices ----

for paid_first, then in ((["G-1"], ["G-1", "G-2"]), (["G-3", "G-4"], ["G-4"])):
    root, sealed = batch([line(6, paid_first, UNIT // 10)])
    tx, _ = pay(root, sealed)
    note(f"paid {'+'.join(paid_first)}", True, tx)
    root, sealed = batch([line(6, then, UNIT // 10)])
    refuse_pay(f"{'+'.join(then)} after {'+'.join(paid_first)}", "AlreadyPaid", root, sealed)
root, sealed = batch([line(6, ["G-5", "G-6", "g5"], UNIT // 10)])
refuse_pay("same invoice twice in a line", "RepeatedKey", root, sealed)
root, sealed = batch([line(6, ["G-5", "G-6"], UNIT // 10), line(6, ["G-7", "G-5"], UNIT // 10)])
refuse_pay("same invoice in two lines of a batch", "AlreadyPaid", root, sealed)
root, sealed = batch([line(6, ["G-8", "G-9"], UNIT // 10)])
refuse_pay(
    "invoices in another order than approved", "LineNotInBatch", root, [{**sealed[0], "keys": sealed[0]["keys"][::-1]}]
)

root, sealed = batch([line(0, " -/ ", UNIT)])
refuse_pay("rule 3: no invoice reference", "NoReference", root, sealed)

# ---- Rule 4: what one person may approve ----

c.wait_until(c.time() + WINDOW)  # forget the batches above
note("the whole limit is free again after the window", view("left_for_one") == LIMIT)
small_root, small = batch([line(2, "SPLIT-1", 3 * UNIT)], people=[alice])
used_at = c.time()
root, sealed = batch([line(2, "SPLIT-2", 3 * UNIT)], people=[alice])
tx, _ = pay(small_root, small)
note("rule 4: one approval is enough below the limit", balance(suppliers[2]) == 3 * UNIT, tx)
refuse_pay("second part of a split payment, same approver", "SecondApprovalNeeded", root, sealed)
other_root, other = batch([line(2, "SPLIT-3", 3 * UNIT)], people=[bob])
refuse_pay("third part of a split payment, another approver", "SecondApprovalNeeded", other_root, other)
refuse(
    "same person approving twice",
    "SamePerson",
    "approve",
    c.approve_args(root, 3 * UNIT, 1, view("batch", scval.to_bytes(root))["expires"], alice),
    alice,
    root=root,
)
c.approve_again(root, bob)
tx, _ = pay(root, sealed)
note("rule 4: split payment paid with two approvals", balance(suppliers[2]) == 6 * UNIT, tx)
c.wait_until(used_at + WINDOW)
root, sealed = batch([line(2, "LATER", 2 * UNIT)], people=[alice])
tx, _ = pay(root, sealed)
note("rule 4: one approval is enough again after the window", balance(suppliers[2]) == 8 * UNIT, tx)

expires = c.time() + 3600
for amount in (0, -1):
    new_root = os.urandom(32)
    refuse(
        f"batch total {amount}",
        "BadAmount",
        "approve",
        c.approve_args(new_root, amount, 1, expires, alice),
        alice,
        root=new_root,
    )
    root, sealed = c.seal([line(3, f"N{amount}", amount)])
    c.approve(root, 1, 1, expires, alice)
    refuse_pay(f"line amount {amount}", "BadAmount", root, sealed)
for case, reason, amounts, total in (
    ("sum overflows", "Overflow", (1, 2**127 - 1), 2**127 - 1),
    ("lines add up to more than approved", "OverBatchTotal", (2, 2), 3),
):
    root, sealed = c.seal([line(3, f"{reason}-{i}", amount) for i, amount in enumerate(amounts)])
    for who in (alice, bob):
        c.approve(root, total, 2, expires, who)
    refuse_pay(case, reason, root, sealed)

# ---- Rule 5 ----

root, sealed = batch([line(unlinked_id, "X1", UNIT)])
refuse_pay("un-linked payee", "NotLinked", root, sealed)
root, sealed = batch([line(wallet_id, "W1", UNIT)])
tx, _ = pay(root, sealed)
note("rule 5: contract wallet paid", balance(wallet) == UNIT, tx)

carols = scval.to_bytes(ids[9])  # Carol vouched for this supplier, as if it were Carol's own wallet
note("the contract remembers who vouched for a supplier", view("linked_by", carols).address == carol.public_key)
root, sealed = batch([line(9, "OWN", UNIT // 10)], people=[carol])
refuse_pay("approved only by the person who vouched for the supplier", "OnlyLinkerApproved", root, sealed)
c.approve_again(root, bob)
tx, _ = pay(root, sealed)
note("rule 5: paid after another approver approved as well", balance(suppliers[9]) == UNIT // 10, tx)

new_home = suppliers[-1].public_key
moving = scval.to_bytes(ids[4])
stale_root, stale = batch([line(4, "M1", UNIT)])
c.call(suppliers[4], "request_change", moving, address(new_home))
refuse("address change before the wait is over", "TooEarly", "apply_change", [moving], payees=[ids[4]])
c.wait_until(view("change", moving)["ready_at"])
tx, _ = c.call(c.runner, "apply_change", moving)
note("rule 5: address changed after the wait", view("payee", moving).address == new_home, tx)
refuse_pay("approved before the address changed", "LineNotInBatch", stale_root, stale)

thief, lost = Keypair.random(), scval.to_bytes(ids[3])
c.net.fund(thief)
refuse(
    "a new address without a code",
    "NotVouched",
    "link_payee",
    c.link_args(Keypair.random(), ids[3], thief.public_key),
    thief,
    payees=[ids[3]],
)
code = c.vouch(ids[3], bob)
refuse(
    "a new address with another code",
    "SCE_CRYPTO/SCEC_INVALID_INPUT",
    "link_payee",
    c.link_args(Keypair.random(), ids[3], thief.public_key),
    thief,
    payees=[ids[3]],
)
tx, _ = c.call(suppliers[-2], "link_payee", *c.link_args(code, ids[3], suppliers[-2].public_key))
change = view("change", lost)
note("rule 5: a supplier who lost the wallet waits too", change["by"].address == bob.public_key, tx)
c.call(alice, "cancel_change", lost, address(alice))

# ---- Rule 7 ----

root, sealed = batch([line(5, "E1", UNIT)], life=25)
c.wait_until(view("batch", scval.to_bytes(root))["expires"])
refuse_pay("expired batch", "BatchExpired", root, sealed)
root, sealed = batch([line(5, "C1", UNIT)])
c.call(bob, "cancel", scval.to_bytes(root), address(bob))
refuse_pay("cancelled batch", "BatchCancelled", root, sealed)
root, sealed = batch([line(5, "P1", UNIT)])
c.call(alice, "pause", address(alice))
refuse_pay("paused", "Paused", root, sealed)
c.call(alice, "resume", address(alice))
refuse("resume twice by one approver", "SamePerson", "resume", [address(alice)], alice, writes_instance=True)
c.call(bob, "resume", address(bob))
tx, result = pay(root, sealed)
note("rule 7: paid after two approvers resumed", balance(suppliers[5]) == UNIT, tx, lines=1, fee_xlm=bf.fee_xlm(result))

# ---- Changing the approvers ----

dave, erin = Keypair.random(), Keypair.random()
c.net.fund(dave, erin)
joins = {who: c.net.person(who) for who in (dave, erin)}


def request(remove, add):
    """Alice and Bob ask for a change. Returns its arguments."""
    names = [optional(remove), joins[add] if add else optional(None)]
    for who in (alice, bob):
        c.call(who, "request_approver_change", *names, address(who))
    return names


def approvers():
    return [p["address"].address for p in view("config")["people"]]


def addresses(*people):
    return [p.public_key for p in people]


def when_ready(names):
    c.wait_until(view("approver_change", *names)["ready_at"])


names = request(None, dave)
refuse(
    "new approver before the wait is over",
    "TooEarly",
    "apply_approver_change",
    names,
    change=names,
    writes_instance=True,
)
when_ready(names)
refuse(
    "new approver who did not sign",
    "SCE_AUTH/SCEC_INVALID_ACTION",
    "apply_approver_change",
    names,
    change=names,
    writes_instance=True,
)
tx, _ = c.call(dave, "apply_approver_change", *names)
note("approver added", approvers() == addresses(alice, bob, carol, dave), tx)
names = request(dave, erin)
when_ready(names)
tx, _ = c.call(erin, "apply_approver_change", *names)
note("approver replaced", approvers() == addresses(alice, bob, carol, erin), tx)

# Carol approves three batches, one of them alone. Then Carol is removed.
alone_root, alone = batch([line(7, "R1", UNIT)], people=[carol])
big_root, big = batch([line(7, "R2", LIMIT + 1)], people=[carol, alice])
half_root, half = batch([line(7, "R3", UNIT // 2), line(8, "R4", LIMIT)], people=[alice, carol])
tx, _ = pay(half_root, half[:1])
note("batch above the limit paid in part, approved by two", balance(suppliers[7]) == UNIT // 2, tx)
names = request(carol, None)
refuse(
    "the person to be removed stops it",
    "SamePerson",
    "cancel_approver_change",
    [*names, address(carol)],
    carol,
    change=names,
)
when_ready(names)
tx, _ = c.call(c.runner, "apply_approver_change", *names)
note("approver removed", approvers() == addresses(alice, bob, erin), tx)
refuse_pay("approved only by a removed approver", "SecondApprovalNeeded", alone_root, alone)
refuse_pay("above the limit, one of two approvers was removed", "SecondApprovalNeeded", big_root, big)
refuse_pay("rest of a half paid batch, one of two approvers was removed", "SecondApprovalNeeded", half_root, half[1:])
back = [optional(None), c.net.person(carol)]
refuse(
    "removed address comes back", "BadAddress", "request_approver_change", [*back, address(alice)], alice, change=back
)
c.approve_again(big_root, erin)
tx, _ = pay(big_root, big)
note("paid after a present approver approved as well", balance(suppliers[7]) == UNIT // 2 + LIMIT + 1, tx)

names = request(erin, None)
when_ready(names)
c.call(c.runner, "apply_approver_change", *names)
last = [address(bob), optional(None)]
refuse(
    "fewer than two approvers",
    "TooFewApprovers",
    "request_approver_change",
    [*last, address(alice)],
    alice,
    change=last,
)

# ---- The approval that completes a batch pays it in the same transaction ----

root, sealed = c.seal([line(5, "AT-ONCE", UNIT)])
numbers = c.approve_args(root, UNIT, 1, c.time() + 3600, alice)
began, before = time.time(), balance(suppliers[5])
tx, result = c.call(alice, "approve", *numbers[:-1], c.pay_args(root, sealed)[1])
seconds = round(time.time() - began, 1)
note(
    "approved and paid at once", balance(suppliers[5]) == before + UNIT, tx, seconds=seconds, fee_xlm=bf.fee_xlm(result)
)

# ---- A bill before its day, and one that is signed over ----

due = c.time() + 45
root, sealed = batch([line(5, "WAITS", UNIT) | {"due": due}, line(5, "SIGNED", UNIT), line(5, "NOT-SIGNED", UNIT)])
refuse_pay("before the day that was approved", "TooEarly", root, sealed[:1])
refuse_pay("the day changed", "LineNotInBatch", root, [{**sealed[0], "due": 0}])
new_owner = suppliers[7]
had, rest = balance(new_owner), balance(suppliers[5])


def assign(to, amount=UNIT):
    return [scval.to_bytes(root), bf.line_value(sealed[1]), address(to), scval.to_int128(amount)]


said = {"root": root, "lines": sealed[1:2]}
refuse("signed over to the company itself", "BadAddress", "assign", assign(c.contract), suppliers[5], auth=[], **said)
tx, _ = c.call(suppliers[5], "assign", *assign(new_owner, UNIT * 3 // 4))
note("the supplier pays another one with a part of the bill", True, tx)
aside = c.view("set_aside", scval.to_bytes(sealed[1]["keys"][0]))
note("the contract says what it keeps for it", [p["amount"] for p in aside["parts"]] == [UNIT * 3 // 4])
everything = c.balance(c.contract)
taken, out = batch([line(6, "EVERYTHING", everything)])
refuse_pay("the company takes all its money out, with what is set aside", "NotCovered", taken, out)
too_much = assign(c.approvers[0], UNIT // 2)
refuse(
    "more than what is left of the bill",
    "BadAmount",
    "assign",
    too_much,
    suppliers[5],
    **said,
    auth=[bf.signed_by_source(c.contract, "assign", too_much)],
)
refuse(
    "a part so small that others would not fit",
    "PartTooSmall",
    "assign",
    assign(suppliers[8], UNIT // 25),
    suppliers[5],
    **said,
    touches=[bf.balance_key(c.token, USDC, suppliers[8].public_key)],
    auth=[bf.signed_by_source(c.contract, "assign", assign(suppliers[8], UNIT // 25))],
)
third, had_third = suppliers[8], balance(suppliers[8])


def hand_on(amount):
    keys = scval.to_vec([scval.to_bytes(k) for k in sealed[1]["keys"]])
    return [keys, address(new_owner), address(third), scval.to_int128(amount)]


touched = {"lines": sealed[1:2], "touches": [bf.balance_key(c.token, USDC, third.public_key)]}
refuse("more than its own part", "BadAmount", "pass_on", hand_on(UNIT), new_owner, **touched)
tx, _ = c.call(new_owner, "pass_on", *hand_on(UNIT // 2))
note("that one pays a third company with its part", c.view("all_set_aside") == UNIT * 3 // 4, tx)
refuse("the same part once more", "BadAmount", "pass_on", hand_on(UNIT // 2), new_owner, **touched)
c.call(alice, "cancel", scval.to_bytes(root), address(alice))
refuse_pay("cancelled", "BatchCancelled", root, sealed[2:])
refuse_pay("cancelled, also the bill that paid somebody", "BatchCancelled", root, sealed[1:2])
more = assign(third, UNIT // 4)
refuse(
    "the supplier uses more of the cancelled bill",
    "NothingToAssign",
    "assign",
    more,
    suppliers[5],
    **said,
    touches=touched["touches"],
    auth=[bf.signed_by_source(c.contract, "assign", more)],
)
for who in (new_owner, third):
    keys = scval.to_vec([scval.to_bytes(k) for k in sealed[1]["keys"]])
    tx, _ = c.call(c.runner, "pay_part", keys, address(who))
note(
    "after a cancel two have their locked parts, and the supplier nothing",
    (balance(new_owner), balance(third), balance(suppliers[5]), c.view("all_set_aside"))
    == (had + UNIT // 4, had_third + UNIT // 2, rest, 0),
    tx,
)

# ---- An offer ends with the approval that it was made for ----

root, sealed = batch([line(5, "OFFERED", UNIT) | {"due": c.time() + 3600}])
c.call(suppliers[5], "offer", scval.to_bytes(root), bf.line_value(sealed[0]), scval.to_int128(UNIT))
c.call(alice, "cancel", scval.to_bytes(root), address(alice))
root, sealed = batch([line(5, "OFFERED", UNIT // 10) | {"due": c.time() + 3600}])
old = [scval.to_bytes(root), bf.line_value(sealed[0]), scval.to_int128(UNIT), address(bob)]
refuse("an offer from an approval that was cancelled", "NoOffer", "pay_early", old, bob, root=root, lines=sealed)
same = line(5, "SAME LIST", UNIT) | {"due": c.time() + 3600}
root, sealed = batch([same])
c.call(suppliers[5], "offer", scval.to_bytes(root), bf.line_value(sealed[0]), scval.to_int128(UNIT // 2))
c.call(alice, "cancel", scval.to_bytes(root), address(alice))
note("two people approve the same list again after a cancel", batch([same])[0] == root)
old = [scval.to_bytes(root), bf.line_value(sealed[0]), scval.to_int128(UNIT // 2), address(bob)]
refuse("the offer from before the cancel", "NoOffer", "pay_early", old, bob, root=root, lines=sealed)

# ---- A part is paid alone when there is no money for the rest of the bill ----

holds, day = c.balance(c.contract), c.time() + 45
piece = (holds + UNIT) // 10
root, sealed = batch([line(5, "LARGE", holds + UNIT) | {"due": day}])
alone = [scval.to_bytes(root), bf.line_value(sealed[0]), address(third), scval.to_int128(piece)]
c.call(suppliers[5], "assign", *alone)
part = [scval.to_vec([scval.to_bytes(k) for k in sealed[0]["keys"]]), address(third)]
touched = {"lines": sealed, "touches": [bf.balance_key(c.token, USDC, third.public_key)]}
refuse("a part before its day", "TooEarly", "pay_part", part, **touched)
c.wait_until(day + 5)
refuse_pay("the bill, with less money than it needs", "NotCovered", root, sealed)
had_third = balance(third)
tx, _ = c.call(c.runner, "pay_part", *part)
note("its part is paid alone", balance(third) == had_third + piece, tx)
refuse("the part once more", "NothingToAssign", "pay_part", part, **touched)
c.call(alice, "allow_set_aside", *c.limit_of(5, 0), address(alice))
refuse(
    "a part after an approver ended it",
    "OverAsideLimit",
    "assign",
    alone,
    suppliers[5],
    root=root,
    **touched,
    auth=[bf.signed_by_source(c.contract, "assign", alone)],
)
c.wait_until(due + 5)
root, sealed = batch([line(5, "WAITS", UNIT) | {"due": due}])
tx, _ = pay(root, sealed)
note("paid on its day", True, tx)

# ---- 25 lines in one transaction ----

lines = [line(i, f"RUN-{i}", UNIT // 8 + i) for i in range(26) if i != 4]
start = {l["payee_hash"]: balance(c.addresses[l["payee_hash"]]) for l in lines}
root, sealed = batch(lines)
began = time.time()
tx, result = pay(root, sealed)
seconds = round(time.time() - began, 1)
exact = all(balance(c.addresses[l["payee_hash"]]) == start[l["payee_hash"]] + l["amount"] for l in lines)
note(
    f"{len(lines)} lines to {len(start)} suppliers in one transaction, every balance exact",
    exact and len(lines) == 25,
    tx,
    seconds=seconds,
    fee_xlm=bf.fee_xlm(result),
)

# ---- Most lines in one transaction ----


def most_lines(name, lines, start):
    """Sends fewer and fewer lines until the network accepts, then pays the rest."""
    root, sealed = batch(lines)
    rejected = {}
    for size in range(start, 0, -1):
        try:
            tx, result = pay(root, sealed[:size])
            break
        except bf.Refused as error:
            rejected[size] = str(error)[:300]
            print("too many:", size, rejected[size].replace("\n", " "), flush=True)
    note(
        f"most lines in one transaction, {name}",
        True,
        tx,
        lines=size,
        fee_xlm=bf.fee_xlm(result),
        bytes=len(bf.xdr.TransactionEnvelope.from_xdr(result.envelope_xdr).to_xdr_bytes()),
    )
    note("one line more is refused", size + 1 in rejected, reason=rejected.get(size + 1, ""))
    tx, _ = pay(root, sealed[size:])
    note(
        "rule 8: rest of the batch paid in a second call",
        view("batch", scval.to_bytes(root))["paid_count"] == len(lines),
        tx,
    )


payable = [i for i in range(SUPPLIERS) if i != 4]
most_lines("1 invoice each", [line(i, f"MAX-{i}", UNIT // 100) for i in payable[:40]], 35)
most_lines("2 invoices each", [line(i, [f"TWO-{i}", f"TWO-B{i}"], UNIT // 100) for i in payable[:36]], 33)
most_lines("20 invoices each", [line(i, [f"M{n}-{i}" for n in range(20)], UNIT // 100) for i in payable[:12]], 10)

# ---- Parts wait for money, and one customer payment locks them ----

holds, customer = c.balance(c.contract), suppliers[1]
for who in (alice, bob):
    c.call(who, "allow_set_aside", *c.limit_of(5, holds + 3 * UNIT), address(who))
waiting = line(5, "WAITING", holds + 2 * UNIT) | {"due": c.time() + 3600}
root, sealed = batch([waiting])
asked = [scval.to_bytes(root), bf.line_value(sealed[0]), address(third), scval.to_int128(holds + UNIT)]
touched = {"root": root, "lines": sealed, "touches": [bf.balance_key(c.token, USDC, third.public_key)]}
now = [bf.signed_by_source(c.contract, "assign", asked)]
refuse("a part that the company has no money for", "NotCovered", "assign", asked, suppliers[5], auth=now, **touched)
tx, _ = c.call(suppliers[5], "assign_waiting", *asked)
key = scval.to_bytes(sealed[0]["keys"][0])
note(
    "it waits, and nothing is set aside",
    (c.view("set_aside", key)["locked"], c.view("all_set_aside")) == (False, 0),
    tx,
)
refuse("locked before the money is there", "NotCovered", "lock", asked[:2], **touched)
c.call(alice, "cancel", scval.to_bytes(root), address(alice))
note(
    "approved again after a cancel, the old part is gone", batch([waiting])[0] == root and not c.view("set_aside", key)
)
refuse("the old part is locked", "NothingToAssign", "lock", asked[:2], **touched)
c.call(suppliers[5], "assign_waiting", *asked)
tx, _ = c.net.call(customer, c.token, "transfer", [address(customer), address(c.contract), scval.to_int128(UNIT)])
note("a customer pays the company", c.balance(c.contract) == holds + UNIT, tx)
tx, _ = c.call(c.runner, "lock", *asked[:2])
note("then anyone locks it", (c.view("set_aside", key)["locked"], c.view("all_set_aside")) == (True, holds + UNIT), tx)
refuse("locked twice", "NothingToAssign", "lock", asked[:2], **touched)
c.finish()
