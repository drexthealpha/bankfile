"""One bill of 800 from its approval to its payment, on Stellar's test network. Its supplier pays two companies with it, and
one of them pays a third. A customer pays, one call locks the money of all three, and the buyer cannot take it out. On the
bill's day one payment pays all four. Prints every transaction.

    pip install ./contract/testnet && python contract/client/tests/one_bill_on_testnet.py"""

import os
import time
from pathlib import Path

import bankfile_client as bf
from payouts import Payouts, Plan
from stellar_sdk import Keypair, scval

WASM = Path(__file__).resolve().parents[2] / "wasm/bankfile.wasm"
LUMEN, SOON = 10**7, 300  # seconds until the bill's day: enough for every step before it


def main():
    net = bf.Testnet()
    ana, ben, carla, runner, customer, anybody, steel, ore, truck, mine, own = (Keypair.random() for _ in range(11))
    net.fund(ana, ben, carla, runner, customer, anybody, steel, ore, truck, mine, own)
    buyer = Payouts.create(WASM.read_bytes(), "Buyer", os.urandom(32), runner, [ana, ben, carla])
    print("contract", buyer.contract)
    buyer.link("Steel", steel, carla)
    buyer.link("the buyer itself", own, carla)
    buyer.allow_set_aside("Steel", 800 * LUMEN, ana, ben)
    print("the buyer holds 270:", buyer.fund(270 * LUMEN, runner))

    due = int(time.time()) + SOON
    line = {"keys": [buyer._key("Steel", "INV-1")], "seq": 1, "payee_hash": buyer._payee("Steel")}
    line |= {"amount": 800 * LUMEN, "due": due}
    root, lines = bf.seal([line], {line["payee_hash"]: steel.public_key}, buyer.token)
    bill, line = Plan(root, lines, 800 * LUMEN, due + 86400), lines[0]
    print("key", line["keys"][0].hex())
    print("approved:", [buyer.approve(bill, who) for who in (ana, ben)])
    sealed = scval.to_bytes(root), bf.line_value(line)
    keys = scval.to_vec([scval.to_bytes(key) for key in line["keys"]])

    def person(who):
        return scval.to_address(who.public_key)

    def amount(whole):
        return scval.to_int128(whole * LUMEN)

    print("Steel pays Ore 500:", buyer._call(steel, "assign_waiting", *sealed, person(ore), amount(500)))
    print("Steel pays Truck 200:", buyer._call(steel, "assign_waiting", *sealed, person(truck), amount(200)))
    print("Ore pays Mine 300:", buyer._call(ore, "pass_on", keys, person(ore), person(mine), amount(300)))
    print("a customer pays 1480:", buyer.fund(1480 * LUMEN, customer))

    # The buyer's own payment to itself is made ready while it is still allowed, and sent after the lock.
    out = buyer.plan([("the buyer itself", "OUT-1", 1100 * LUMEN)])
    for who in (ana, ben):
        buyer.approve(out, who)
    words = [scval.to_bytes(out.root), scval.to_vec([bf.line_value(x) for x in out.lines])]
    ready = net.prepare(net.builder(runner).append_invoke_contract_function_op(buyer.contract, "pay", words).build())
    print("one call locks 700:", buyer._call(anybody, "lock", *sealed))
    tx, result = net.send(ready, runner)
    if result.status.value != "FAILED":
        raise SystemExit(f"{tx}: the buyer took out money that is locked")
    print("the buyer cannot take out 1100 of its 1750:", tx, bf.refusal(result))

    people = {"Ore": ore, "Mine": mine, "Truck": truck, "Steel": steel}

    def has():
        return [net.view(runner, buyer.token, "balance", [person(who)]) for who in people.values()]

    time.sleep(max(0, due + 10 - time.time()))
    before = has()
    print("one payment pays all four:", buyer.pay(bill))
    got = [(now - was) // LUMEN for now, was in zip(has(), before)]
    print(dict(zip(people, got)))
    if got != [200, 300, 200, 100]:
        raise SystemExit("Somebody did not get the right money.")


if __name__ == "__main__":
    main()
