"""Tries every function of the contract on Stellar testnet as four different callers.

Usage: python who_may_call.py <result.json>     (needs stellar-sdk 17)

stranger   an account the company does not know; it names itself
server     sends transactions for the company; it names an approver whose signature it does not have
approver   one real approver, alone
removed    someone who was an approver and signs correctly
"""

import bankfile_client as bf
from company import UNIT, Company, address, optional
from stellar_sdk import Keypair, scval, xdr

NO_SIGNATURE = "SCE_AUTH/SCEC_INVALID_ACTION"

c = Company(approvers=4, suppliers=3, limit=2 * UNIT, wait=20, window=3600, funds=5)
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


def approvers_only(function, *args, then=None, **touched):
    """Refused for everyone outside. `then` tells what one approver alone achieves: (description, check)."""
    for role, (sender, named, reason) in OUTSIDERS.items():
        c.refuse(f"{function} as {role}", reason, function, [*args, address(named)], sender, **touched)
    if then:
        tx, _ = c.call(carol, function, *args, address(carol))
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
link = [scval.to_bytes(new_id), address(c.suppliers[1])]
approvers_only("link_payee", *link, payees=[new_id])
c.refuse(
    "link_payee as one approver, without the supplier",
    NO_SIGNATURE,
    "link_payee",
    [*link, address(carol)],
    carol,
    payees=[new_id],
)

approvers_only(
    "request_change",
    payee,
    address(stranger),
    payees=[c.ids[0]],
    then=("asked, but the wait has not started", lambda: c.view("change", payee)["ready_at"] is None),
)
not_yet("apply_change", [payee], "TooEarly", "asked by one", payees=[c.ids[0]])
approvers_only("cancel_change", payee, payees=[c.ids[0]], then=("stopped", lambda: c.view("change", payee) is None))

# ---- Approvers ----

swap = [address(bob), address(erin)]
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
numbers = c.approve_args(root, 3 * UNIT, 1, c.time() + 3600, alice)[:-1]
pay_all("not approved", "BatchNotFound", root, sealed)
approvers_only(
    "approve", *numbers, root=root, then=("approved, needs a second", lambda: c.view("batch", numbers[0])["needs_two"])
)
pay_all("above the limit, approved by one", "SecondApprovalNeeded", root, sealed)
approvers_only("cancel", numbers[0], root=root, then=("stopped", lambda: c.view("batch", numbers[0])["cancelled"]))

first = c.line(0, "SMALL", UNIT)
root, sealed = c.batch([first], people=[carol])
tx, _ = c.net.call(stranger, c.contract, "pay", c.pay_args(root, sealed))
c.note("pay as stranger, approved: goes to the supplier and nowhere else", c.balance(c.suppliers[0]) == UNIT, tx)
pay_all("already paid", "AlreadyPaid", root, sealed)

c.call(c.suppliers[1], "link_payee", *link, address(carol), cosigners={carol.public_key: bf.sign_as(carol)})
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
kept = []


def sign_and_keep(entry, valid_until):
    kept.append(bf.sign_as(alice)(entry, valid_until))
    return kept[-1]


tx, _ = c.call(c.runner, "approve", *signed_args, cosigners={alice.public_key: sign_and_keep})
c.note(
    "server passes on an approval that alice signed",
    c.view("batch", scval.to_bytes(one))["first"].address == alice.public_key,
    tx,
)
credentials = kept[0].credentials.address or kept[0].credentials.address_v2
nonce = xdr.LedgerKey(
    xdr.LedgerEntryType.CONTRACT_DATA,
    contract_data=xdr.LedgerKeyContractData(
        credentials.address,
        xdr.SCVal(xdr.SCValType.SCV_LEDGER_KEY_NONCE, nonce_key=xdr.SCNonceKey(credentials.nonce)),
        xdr.ContractDataDurability.TEMPORARY,
    ),
)
signature_entries = [
    nonce,
    xdr.LedgerKey(xdr.LedgerEntryType.ACCOUNT, account=xdr.LedgerKeyAccount(alice.xdr_account_id())),
]
c.refuse(
    "server uses that signature for another batch",
    NO_SIGNATURE,
    "approve",
    other_args,
    root=other,
    auth=kept,
    touches=signature_entries,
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
    "payee": [payee],
    "linked_by": [payee],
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
approvers_only("pause", writes_instance=True, then=("paused", lambda: c.view("config")["paused"]))
approvers_only(
    "resume", writes_instance=True, then=("still paused, needs a second", lambda: c.view("config")["paused"])
)
c.finish()
