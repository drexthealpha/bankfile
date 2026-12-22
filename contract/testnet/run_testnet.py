"""Runs the contract on Stellar testnet with Circle's test USDC.

Usage: python run_testnet.py <result.json>     (needs stellar-sdk 17)

New keys are made for each run, kept in memory, and never printed or saved.
Every refusal skips simulation, so the ledger itself records the failure.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from stellar_sdk import Asset, Keypair, scval
from stellar_sdk.soroban_rpc import GetTransactionStatus

import bankfile_client as bf

USDC = Asset("USDC", "GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5")
UNIT = 10_000_000
LIMIT = 5 * UNIT
WAIT = 40  # seconds before an address change is used
SUPPLIERS = 50
COMPANY = "Test Company"

net = bf.Testnet()
wasm_folder = Path(__file__).resolve().parent.parent / "wasm"
wasm = (wasm_folder / "bankfile.wasm").read_bytes()
wallet_wasm = (wasm_folder / "test_wallet.wasm").read_bytes()
salt = os.urandom(32)
runner, alice, bob, carol = [Keypair.random() for _ in range(4)]
approvers = [alice, bob, carol]
suppliers = [Keypair.random() for _ in range(SUPPLIERS)]
rows = []


def note(case, good, tx="", **more):
    rows.append({"case": case, "ok": bool(good), "tx": tx, **more})
    print("PASS" if good else "FAIL", case, tx, more or "", flush=True)


# ---- Set-up: accounts, test money, contract ----

net.fund(runner, *approvers)
for i in range(0, SUPPLIERS, 15):
    group = suppliers[i:i + 15]
    builder = net.builder(runner)
    for s in group:
        builder.append_create_account_op(s.public_key, "60")
        builder.append_change_trust_op(USDC, source=s.public_key)
    net.classic(builder, runner, *group)
builder = net.builder(runner).append_change_trust_op(USDC)
builder.append_path_payment_strict_receive_op(runner.public_key, Asset.native(), "1500", USDC, "40", [])
note("swapped free lumens for 40 of Circle's test USDC", True, net.classic(builder, runner))

token = USDC.contract_id(bf.PASSPHRASE)
tx, contract, fees = net.deploy(runner, wasm, [
    scval.to_vec([scval.to_address(a.public_key) for a in approvers]),
    scval.to_address(token), scval.to_int128(LIMIT), scval.to_uint64(WAIT)])
note("deployed", True, tx, contract=contract, token=token, wasm_bytes=len(wasm),
     wasm_hash=bf.hashlib.sha256(wasm).hexdigest(), upload_and_create_xlm=fees)
owner = Keypair.random()
tx, wallet, _ = net.deploy(runner, wallet_wasm, [scval.to_bytes(owner.raw_public_key())])
note("deployed the test contract wallet", True, tx, wallet=wallet)


def address(a):
    return scval.to_address(a if isinstance(a, str) else a.public_key)


def view(name, *args):
    return net.view(runner, contract, name, list(args))


def balance(who):
    return net.view(runner, token, "balance", [address(who)])


def ledger_time():
    return net.rpc.get_ledgers(net.rpc.get_latest_ledger().sequence, limit=1).ledgers[0].ledger_close_time


def wait_until(when):
    while ledger_time() < when:
        time.sleep(2)


tx, _ = net.call(runner, token, "transfer", [address(runner), address(contract), scval.to_int128(39 * UNIT)])
note("company put 39 test USDC in the contract", True, tx)

ids = [bf.payee_hash(salt, COMPANY, f"S{i}") for i in range(SUPPLIERS)]
wallet_id = bf.payee_hash(salt, COMPANY, "WALLET")
unlinked_id = bf.payee_hash(salt, COMPANY, "UNLINKED")
addresses = {h: s.public_key for h, s in zip(ids, suppliers)}
addresses[wallet_id] = wallet
addresses[unlinked_id] = suppliers[0].public_key


def link(payee, supplier):
    args = [scval.to_bytes(payee), address(supplier), address(alice)]
    return net.call(supplier, contract, "link_payee", args, {alice.public_key: bf.sign_as(alice)})


with ThreadPoolExecutor(5) as pool:
    linked = list(pool.map(link, ids, suppliers))
note(f"linked {SUPPLIERS} suppliers, each signed by the supplier and an approver", True, linked[0][0],
     fee_xlm=bf.fee_xlm(linked[0][1]))
tx, _ = net.call(alice, contract, "link_payee", [scval.to_bytes(wallet_id), address(wallet), address(alice)],
                 {wallet: bf.sign_as_wallet(owner)})
note("linked a contract wallet with its own signature", view("payee", scval.to_bytes(wallet_id)).address == wallet, tx)


# ---- Helpers for batches ----

def line(supplier, invoices, amount, seq=1):
    """`supplier` is an index or a payee hash. `invoices` is one reference or a list."""
    payee = ids[supplier] if isinstance(supplier, int) else supplier
    invoices = [invoices] if isinstance(invoices, str) else invoices
    return {"keys": [bf.payment_key(salt, COMPANY, payee.hex(), i) for i in invoices], "seq": seq,
            "payee_hash": payee, "amount": amount}


def approve_args(root, total, count, expires, who):
    return [scval.to_bytes(root), scval.to_int128(total), scval.to_uint32(count), scval.to_uint64(expires), address(who)]


def approve(root, total, count, expires, who):
    return net.call(who, contract, "approve", approve_args(root, total, count, expires, who))


def batch(lines, people=(alice,), life=3600):
    root, sealed = bf.seal(lines, addresses, token)
    expires = ledger_time() + life
    for who in people:
        approve(root, sum(l["amount"] for l in lines), len(lines), expires, who)
    return root, sealed


def pay_args(root, lines):
    return [scval.to_bytes(root), scval.to_vec([bf.line_value(l) for l in lines])]


def pay(root, lines):
    return net.call(runner, contract, "pay", pay_args(root, lines))


def refuse(case, expected, function, args, root=None, lines=(), payees=(), source=runner, writes_instance=False):
    """Puts a call on the ledger without simulating it, and checks the reason and that no money moved."""
    write = [bf.data_key(contract, "Batch", root)] if root else []
    for key in (k for l in lines for k in l["keys"]):
        write += [bf.data_key(contract, "Paid", key), bf.data_key(contract, "Repeat", key)]
    for payee in {l["payee_hash"] for l in lines} | set(payees):
        write += [bf.data_key(contract, "Payee", payee), bf.data_key(contract, "Change", payee)]
        write.append(bf.balance_key(token, USDC, addresses[payee]))
    write = list({k.to_xdr(): k for k in write + [bf.balance_key(token, USDC, contract)]}.values())
    read = [bf.code_key(wasm), bf.instance_key(token)]
    (write if writes_instance else read).append(bf.instance_key(contract))
    before = balance(contract)
    builder = net.builder(source).append_invoke_contract_function_op(
        contract, function, args, [bf.signed_by_source(contract, function, args)] if source in approvers else None)
    builder.set_soroban_data(bf.soroban_data(read, write))
    tx, result = net.send(builder.build(), source)
    reason = "ACCEPTED" if result.status == GetTransactionStatus.SUCCESS else bf.refusal(result)
    note(f"refused: {case}", reason == expected and balance(contract) == before, tx, reason=reason)


def refuse_pay(case, expected, root, lines):
    refuse(case, expected, "pay", pay_args(root, lines), root, lines)


# ---- Rules 1 to 4 ----

first = line(0, "INV-1", UNIT)
root, sealed = batch([first, line(1, "INV-2", 2 * UNIT)])
note("Python and the contract make the same line hash",
     view("line_hash", bf.line_value(sealed[0])) == bf.line_hash(first, addresses[ids[0]], token))
changed = {
    "changed amount": {"amount": UNIT + 1}, "changed payee": {"payee_hash": ids[1]},
    "changed key": {"keys": [os.urandom(32)]},
}
for case, change in changed.items():
    refuse_pay(case, "LineNotInBatch", root, [{**sealed[0], **change}])
tx, _ = pay(root, sealed)
note("rules 1, 4: small batch paid on one approval", balance(suppliers[0]) == UNIT, tx)
refuse_pay("same batch sent again", "AlreadyPaid", root, sealed)
root, sealed = batch([line(0, "inv 1", 2 * UNIT)])
refuse_pay("remade file, same invoice, other amount", "AlreadyPaid", root, sealed)

again = line(0, "INV-1", UNIT // 2, seq=2)
root, sealed = batch([again])
refuse_pay("second payment without permission", "RepeatNotApproved", root, sealed)


def approve_repeat(who):
    args = [scval.to_bytes(again["keys"][0]), scval.to_uint32(2), scval.to_int128(again["amount"]),
            scval.to_bytes(again["payee_hash"]), address(who)]
    return net.call(who, contract, "approve_repeat", args)[0]


approve_repeat(alice)
refuse_pay("second payment allowed by the batch approver", "RepeatNotApproved", root, sealed)
approve_repeat(bob)
tx, _ = pay(root, sealed)
paid = view("paid", scval.to_bytes(again["keys"][0]))
note("rule 2: second payment allowed by a second person",
     paid == {"total": UNIT * 3 // 2, "count": 2, "last_seq": 2, "joined": 1}, tx)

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
refuse_pay("invoices in another order than approved", "LineNotInBatch", root,
           [{**sealed[0], "keys": sealed[0]["keys"][::-1]}])

root, sealed = batch([line(0, " -/ ", UNIT)])
refuse_pay("rule 3: no invoice reference", "NoReference", root, sealed)

root, sealed = batch([line(2, "BIG", LIMIT + 1)])
refuse_pay("above the limit with one approval", "SecondApprovalNeeded", root, sealed)
expires = view("batch", scval.to_bytes(root))["expires"]
refuse("same person approving twice", "SamePerson", "approve",
       approve_args(root, LIMIT + 1, 1, expires, alice), root, source=alice)
approve(root, LIMIT + 1, 1, expires, bob)
tx, _ = pay(root, sealed)
note("rule 4: above the limit with two approvals", balance(suppliers[2]) == LIMIT + 1, tx)

for amount in (0, -1):
    new_root = os.urandom(32)
    refuse(f"batch total {amount}", "BadAmount", "approve",
           approve_args(new_root, amount, 1, expires, alice), new_root, source=alice)
    root, sealed = bf.seal([line(3, f"N{amount}", amount)], addresses, token)
    approve(root, 1, 1, expires, alice)
    refuse_pay(f"line amount {amount}", "BadAmount", root, sealed)
root, sealed = bf.seal([line(3, "O1", 1), line(3, "O2", 2**127 - 1)], addresses, token)
for who in (alice, bob):
    approve(root, 2**127 - 1, 2, expires, who)
refuse_pay("sum overflows", "Overflow", root, sealed)
root, sealed = bf.seal([line(3, "U1", 2), line(3, "U2", 2)], addresses, token)
approve(root, 3, 2, expires, alice)
refuse_pay("lines add up to more than approved", "OverBatchTotal", root, sealed)

# ---- Rule 5 ----

root, sealed = batch([line(unlinked_id, "X1", UNIT)])
refuse_pay("un-linked payee", "NotLinked", root, sealed)
root, sealed = batch([line(wallet_id, "W1", UNIT)])
tx, _ = pay(root, sealed)
note("rule 5: contract wallet paid", balance(wallet) == UNIT, tx)

new_home = suppliers[-1].public_key
moving = scval.to_bytes(ids[4])
stale_root, stale = batch([line(4, "M1", UNIT)])
net.call(suppliers[4], contract, "request_change", [moving, address(new_home), address(suppliers[4])])
ready_at = view("change", moving)["ready_at"]
refuse("address change before the wait is over", "TooEarly", "apply_change", [moving], payees=[ids[4]])
wait_until(ready_at)
tx, _ = net.call(runner, contract, "apply_change", [moving])
note("rule 5: address changed after the wait", view("payee", moving).address == new_home, tx)
refuse_pay("approved before the address changed", "LineNotInBatch", stale_root, stale)
net.call(alice, contract, "request_change", [moving, address(suppliers[4]), address(alice)])
refuse("change asked twice by one approver", "SamePerson", "request_change",
       [moving, address(suppliers[4]), address(alice)], payees=[ids[4]], source=alice)
tx, _ = net.call(bob, contract, "cancel_change", [moving, address(bob)])
note("rule 5: waiting change stopped by an approver", view("change", moving) is None, tx)

# ---- Rule 7 ----

root, sealed = batch([line(5, "E1", UNIT)], life=25)
wait_until(view("batch", scval.to_bytes(root))["expires"])
refuse_pay("expired batch", "BatchExpired", root, sealed)
root, sealed = batch([line(5, "C1", UNIT)])
net.call(bob, contract, "cancel", [scval.to_bytes(root), address(bob)])
refuse_pay("cancelled batch", "BatchCancelled", root, sealed)
refuse("approval by a stranger", "NotApprover", "approve", approve_args(root, UNIT, 1, expires, runner), root)
root, sealed = batch([line(5, "P1", UNIT)])
net.call(alice, contract, "pause", [address(alice)])
refuse_pay("paused", "Paused", root, sealed)
net.call(alice, contract, "resume", [address(alice)])
refuse("resume twice by one approver", "SamePerson", "resume", [address(alice)], source=alice, writes_instance=True)
net.call(bob, contract, "resume", [address(bob)])
tx, result = pay(root, sealed)
note("rule 7: paid after two approvers resumed", balance(suppliers[5]) == UNIT, tx, lines=1, fee_xlm=bf.fee_xlm(result))

# ---- 25 lines in one transaction ----

lines = [line(i, f"RUN-{i}", UNIT // 4 + i) for i in range(26) if i != 4]
start = {l["payee_hash"]: balance(addresses[l["payee_hash"]]) for l in lines}
root, sealed = batch(lines, people=(alice, bob))
began = time.time()
tx, result = pay(root, sealed)
seconds = round(time.time() - began, 1)
exact = all(balance(addresses[l["payee_hash"]]) == start[l["payee_hash"]] + l["amount"] for l in lines)
note(f"{len(lines)} lines to {len(start)} suppliers in one transaction, every balance exact",
     exact and len(lines) == 25, tx, seconds=seconds, fee_xlm=bf.fee_xlm(result))
entry = net.rpc.get_ledger_entries([bf.data_key(contract, "Paid", lines[0]["keys"][0])])
life = entry.entries[0].live_until_ledger - entry.latest_ledger
note("paid record's life left, in ledgers", life > 3_000_000, life=life)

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
    note(f"most lines in one transaction, {name}", True, tx, lines=size, fee_xlm=bf.fee_xlm(result),
         bytes=len(bf.xdr.TransactionEnvelope.from_xdr(result.envelope_xdr).to_xdr_bytes()))
    note("one line more is refused", size + 1 in rejected, reason=rejected.get(size + 1, ""))
    tx, _ = pay(root, sealed[size:])
    note("rule 8: rest of the batch paid in a second call",
         view("batch", scval.to_bytes(root))["paid_count"] == len(lines), tx)


payable = [i for i in range(SUPPLIERS) if i != 4]
most_lines("1 invoice each", [line(i, f"MAX-{i}", UNIT // 50) for i in payable[:40]], 37)
most_lines("2 invoices each", [line(i, [f"TWO-{i}", f"TWO-B{i}"], UNIT // 50) for i in payable[:36]], 34)
most_lines("20 invoices each", [line(i, [f"M{n}-{i}" for n in range(20)], UNIT // 50) for i in payable[:12]], 11)

bad = [r["case"] for r in rows if not r["ok"]]
print(f"{len(rows) - len(bad)} of {len(rows)} passed", bad)
Path(sys.argv[1]).write_text(json.dumps({"contract": contract, "token": token, "rows": rows}, indent=1))
sys.exit(bool(bad))
