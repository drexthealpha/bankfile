"""Tries every function of the contract on Stellar testnet as four different callers.

Usage: python who_may_call.py <result.json>     (needs stellar-sdk 17)

stranger   an account the company does not know; it names itself
server     sends transactions for the company; it names an approver whose signature it does not have
approver   one real approver, alone
removed    someone who was an approver and signs correctly
"""

import bankfile_client as bf
from company import UNIT, Company, address, optional
from stellar_sdk import Keypair, scval

NO_SIGNATURE = "SCE_AUTH/SCEC_INVALID_ACTION"

c = Company(approvers=4, suppliers=3, limit=2 * UNIT, wait=60, window=3600, funds=5)
alice, bob, carol, dave = c.approvers
stranger, erin = Keypair.random(), Keypair.random()
c.net.fund(stranger)
for who in (alice, bob):
    c.call(who, "request_approver_change", address(dave), optional(None), address(who))
c.wait_until(c.view("approver_change", address(dave), optional(None))["ready_at"])
c.call(c.runner, "apply_approver_change", address(dave), optional(None))

# role: (who sends, who is named in the call, why the contract refuses)
OUTSIDERS = {
    "stranger": (stranger, stranger, "NotApprover"),
    "server": (c.runner, alice, NO_SIGNATURE),
    "removed": (dave, dave, "NotApprover"),
}
CALLERS = {"stranger": stranger, "server": c.runner, "approver": carol, "removed": dave}


def approvers_only(function, *args, then=None, tail=(), **touched):
    """Refused for everyone outside. `then` tells what one approver alone achieves: (description, check). `tail` comes
    after the name of the approver."""
    for role, (sender, named, reason) in OUTSIDERS.items():
        c.refuse(f"{function} as {role}", reason, function, [*args, address(named), *tail], sender, **touched)
    if then:
        tx, _ = c.call(carol, function, *args, address(carol), *tail)
        c.note(f"{function} as one approver: {then[0]}", then[1](), tx)


def not_yet(function, args, reason, why, **touched):
    """Anyone may send it, but the state of the contract does not allow it yet."""
    for role, sender in CALLERS.items():
        c.refuse(f"{function} as {role}, {why}", reason, function, args, sender, **touched)


def pay_all(why, reason, root, lines):
    not_yet("pay", c.pay_args(root, lines), reason, why, root=root, lines=lines)


# ---- Payees ----

payee, new_id = scval.to_bytes(c.ids[0]), c.payee_id("NEW")
c.addresses[new_id] = c.suppliers[1].public_key
new, code = scval.to_bytes(new_id), Keypair.random()
link = c.link_args(code, new_id, c.suppliers[1].public_key)
not_yet("link_payee", link, "NotVouched", "nobody vouched", payees=[new_id])
approvers_only(
    "vouch",
    new,
    scval.to_bytes(code.raw_public_key()),
    payees=[new_id],
    then=("a code is set, the supplier is not in", lambda: c.view("vouched", new) and not c.view("payee", new)),
)
for role, sender in CALLERS.items():
    own = c.link_args(Keypair.random(), new_id, sender.public_key)
    c.refuse(
        f"link_payee as {role}, without the code",
        "SamePerson" if role == "approver" else "SCE_CRYPTO/SCEC_INVALID_INPUT",
        "link_payee",
        own,
        sender,
        payees=[new_id],
    )

move = [payee, address(stranger)]
for role, sender in CALLERS.items():  # only the supplier's present address may ask
    c.refuse(f"request_change as {role}", NO_SIGNATURE, "request_change", move, sender, payees=[c.ids[0]], auth=[])
c.call(c.suppliers[0], "request_change", *move)
not_yet("apply_change", [payee], "TooEarly", "asked by the supplier", payees=[c.ids[0]])
approvers_only("cancel_change", payee, payees=[c.ids[0]], then=("stopped", lambda: c.view("change", payee) is None))

# ---- Approvers ----

swap = [address(bob), c.net.person(erin)]
approvers_only(
    "request_approver_change",
    *swap,
    change=swap,
    then=("asked, but the wait has not started", lambda: c.view("approver_change", *swap)["ready_at"] is None),
)
not_yet("apply_approver_change", swap, "TooEarly", "asked by one", change=swap, writes_instance=True)
approvers_only(
    "cancel_approver_change", *swap, change=swap, then=("stopped", lambda: c.view("approver_change", *swap) is None)
)

# ---- Batches ----

root, sealed = c.seal([c.line(0, "BIG", 3 * UNIT)])
*numbers, _, later = c.approve_args(root, 3 * UNIT, 1, c.time() + 3600, alice)
pay_all("not approved", "BatchNotFound", root, sealed)
approvers_only(
    "approve",
    *numbers,
    tail=[later],
    root=root,
    then=("approved, needs a second", lambda: c.view("batch", numbers[0])["needs_two"]),
)
pay_all("above the limit, approved by one", "SecondApprovalNeeded", root, sealed)
approvers_only("cancel", numbers[0], root=root, then=("stopped", lambda: c.view("batch", numbers[0])["cancelled"]))

first = c.line(0, "SMALL", UNIT)
root, sealed = c.batch([first], people=[carol])
over = [scval.to_bytes(root), bf.line_value(sealed[0]), address(stranger), scval.to_int128(UNIT)]
for name in ("assign", "assign_waiting"):
    not_yet(name, over, NO_SIGNATURE, "the supplier did not sign", root=root, lines=sealed, auth=[])
tx, _ = c.net.call(stranger, c.contract, "pay", c.pay_args(root, sealed))
c.note("pay as stranger, approved: goes to the supplier and nowhere else", c.balance(c.suppliers[0]) == UNIT, tx)
pay_all("already paid", "AlreadyPaid", root, sealed)
not_yet("assign", over, "NothingToAssign", "already paid", root=root, lines=sealed, auth=[])

passed = c.line(0, "PASSED", UNIT // 10) | {"due": c.time() + 3600}
root, sealed = c.batch([passed], people=[carol])
keys, owner = scval.to_vec([scval.to_bytes(k) for k in sealed[0]["keys"]]), c.suppliers[1]
hand_on = [keys, address(owner), address(stranger), scval.to_int128(1)]
not_yet("pass_on", hand_on, "NothingToAssign", "nobody was paid with the bill", lines=sealed, auth=[])
c.call(
    c.suppliers[0],
    "assign",
    scval.to_bytes(root),
    bf.line_value(sealed[0]),
    address(owner),
    scval.to_int128(UNIT // 10),
)
not_yet("lock", [scval.to_bytes(root), bf.line_value(sealed[0])], "NothingToAssign", "locked", root=root, lines=sealed)
not_yet("pass_on", hand_on, NO_SIGNATURE, "the owner of the part did not sign", lines=sealed, auth=[])
not_yet("pay_part", [keys, address(owner)], "TooEarly", "before its day", lines=sealed)

late = c.line(0, "LATE", UNIT // 4) | {"due": c.time() + 3600}
root, sealed = c.batch([late], people=[carol])
less = [scval.to_bytes(root), bf.line_value(sealed[0]), scval.to_int128(UNIT // 8)]
pay_all("before its day", "TooEarly", root, sealed)
not_yet("offer", less, NO_SIGNATURE, "the supplier did not sign", root=root, lines=sealed, auth=[])
early = [*less, address(carol)]
c.refuse("pay_early as one approver, without an offer", "NoOffer", "pay_early", early, carol, root=root, lines=sealed)
tx, _ = c.call(c.suppliers[0], "offer", *less)
c.note("offer as the supplier: it takes half if it is paid now", True, tx)
had = c.balance(c.suppliers[0])
approvers_only(
    "pay_early",
    *less,
    root=root,
    lines=sealed,
    then=("the supplier has what it offered", lambda: c.balance(c.suppliers[0]) == had + UNIT // 8),
)
pay_all("paid before its day, and the day has not come", "TooEarly", root, sealed)

c.call(c.suppliers[1], "link_payee", *link)
own_root, own = c.batch([c.line(new_id, "OWN", UNIT // 10)], people=[carol])
pay_all("approved only by who linked the supplier", "OnlyLinkerApproved", own_root, own)

again = c.line(0, "SMALL", UNIT // 2, seq=2)
key = scval.to_bytes(again["keys"][0])
approvers_only(
    "approve_repeat",
    key,
    scval.to_uint32(2),
    scval.to_int128(UNIT // 2),
    payee,
    lines=[again],
    then=("allowed for a batch of someone else", lambda: c.view("repeat", key)["seq"] == 2),
)
root, sealed = c.batch([again], people=[carol])
pay_all("repeat and batch by the same approver", "RepeatNotApproved", root, sealed)

# ---- A server that misuses a real signature ----

one, _ = c.seal([c.line(1, "SIGNED", UNIT)])
other, _ = c.seal([c.line(1, "NOT SIGNED", UNIT)])
until = c.time() + 3600
signed_args, other_args = (c.approve_args(r, UNIT, 1, until, alice) for r in (one, other))
page = c.net.page_keys[alice.public_key]
until_ledger = c.net.ask(c.net.rpc.get_latest_ledger).sequence + 500
made = [bf.signed_apart(who, c.contract, "approve", signed_args[:-1], until_ledger) for who in (alice, page)]
kept, signature_entries = [entry for entry, _ in made], [key for _, keys in made for key in keys]
given = {who.public_key: lambda _, __, entry=entry: entry for who, entry in zip((alice, page), kept)}
tx, _ = c.call(c.runner, "approve", *signed_args, cosigners=given)
c.note(
    "server passes on an approval that alice signed",
    c.view("batch", scval.to_bytes(one))["first"].address == alice.public_key,
    tx,
)
c.refuse(
    "server uses that signature for another batch",
    NO_SIGNATURE,
    "approve",
    other_args,
    root=other,
    auth=kept,
    touches=signature_entries,
)
other_page = bf.signed_apart(Keypair.random(), c.contract, "approve", other_args[:-1], until_ledger)[0]
wallet_only, touched = bf.signed_apart(alice, c.contract, "approve", other_args[:-1], until_ledger)
for case, entries in (("alone", [wallet_only]), ("with the thief's own page key", [wallet_only, other_page])):
    c.refuse(
        f"alice's wallet signed on a thief's page, {case}",
        NO_SIGNATURE,
        "approve",
        other_args,
        root=other,
        auth=entries,
        touches=touched,
    )
c.call(carol, "cancel", scval.to_bytes(one), address(carol))
c.refuse(
    "server uses that signature again after the batch was cancelled",
    "SCE_AUTH/SCEC_EXISTING_VALUE",
    "approve",
    signed_args,
    root=one,
    auth=kept,
    touches=signature_entries,
)

# ---- Set-up, views, emergency stop ----

not_yet("__constructor", c.setup, "SCE_CONTEXT/SCEC_INVALID_ACTION", "after set-up", writes_instance=True)
root = scval.to_bytes(root)
views = {
    "paid": [key],
    "will_pay": over[:2],
    "payee": [payee],
    "linked_by": [payee],
    "vouched": [payee],
    "set_aside": [key],
    "all_set_aside": [],
    "aside_of": [payee],
    "batch": [root],
    "change": [payee],
    "approver_change": swap,
    "left_for_one": [],
    "repeat": [key],
    "config": [],
    "line_hash": [bf.line_value({**again, "proof": []})],
}
for name, args in views.items():
    answers = [c.net.view(who, c.contract, name, args) for who in CALLERS.values()]
    c.note(f"{name}: read-only, the same answer for all four", all(a == answers[0] for a in answers))
approvers_only(
    "allow_set_aside",
    *c.limit_of(0, 50 * UNIT),
    payees=[c.ids[0]],
    then=("asked, needs a second", lambda: c.view("aside_of", payee)["most"] == 5 * UNIT),
)
approvers_only("pause", writes_instance=True, then=("paused", lambda: c.view("config")["paused"]))
approvers_only(
    "resume", writes_instance=True, then=("still paused, needs a second", lambda: c.view("config")["paused"])
)
c.finish()
