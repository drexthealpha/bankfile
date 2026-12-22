"""Shows on testnet that an archived paid record still stops a second payment.

Usage: python archived_record.py make <state.json>      today
       python archived_record.py check <state.json>     from 7 days later, at most 28 days later

The network archives an entry only after 7 days without use, so this cannot be shown in one run. `make` pays one line of
a two-line batch that stays approved for 29 days. `check` needs no key of the company, because anyone may call `pay`.
The state file holds no secret.
"""
import json
import sys
from pathlib import Path

from stellar_sdk import Keypair, scval

import bankfile_client as bf
from company import UNIT, Company


def make():
    c = Company(approvers=2, suppliers=1, limit=5 * UNIT, wait=60, window=3600, funds=2)
    root, sealed = c.batch([c.line(0, "PAID", UNIT), c.line(0, "OPEN", UNIT)], life=29 * 24 * 3600)
    tx, _ = c.pay(root, sealed[:1])
    call = [value.to_xdr() for value in c.pay_args(root, sealed[:1])]
    return {"contract": c.contract, "paid_in": tx, "key": sealed[0]["keys"][0].hex(), "pay": call}


def check(state):
    net, caller = bf.Testnet(), Keypair.random()
    key = bytes.fromhex(state["key"])
    found = net.rpc.get_ledger_entries([bf.data_key(state["contract"], "Paid", key)])
    now = found.latest_ledger
    until = found.entries[0].live_until_ledger if found.entries else 0
    print(f"ledger {now}, record lives until {until or 'evicted'}:", "NOT archived yet" if until >= now else "archived")
    net.fund(caller)
    print("paid() says", net.view(caller, state["contract"], "paid", [scval.to_bytes(key)]))
    try:
        tx, _ = net.call(caller, state["contract"], "pay", [bf.xdr.SCVal.from_xdr(v) for v in state["pay"]])
        print("FAIL: paid a second time in", tx)
    except bf.Refused as refusal:
        code = bf.ERRORS.index("AlreadyPaid") + 1
        print("PASS: AlreadyPaid" if f"#{code})" in str(refusal) else f"FAIL: other reason: {refusal}")


action, file = sys.argv[1], Path(sys.argv[2])
if action == "make":
    file.write_text(json.dumps(make(), indent=1))
else:
    check(json.loads(file.read_text()))
