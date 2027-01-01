"""Two companies, each with a payout contract of its own, on Stellar's test network. The first company's customer pays, and
on the bill's day anybody carries the money through both contracts in one transaction. Prints every transaction.

    pip install ./contract/testnet && python contract/client/tests/two_companies_on_testnet.py"""

import os
import time
from pathlib import Path

import bankfile_client as bf
from payouts import Payouts, Plan
from stellar_sdk import Keypair, scval

HERE = Path(__file__).resolve().parent
LUMEN, SOON = 10**7, 240  # seconds until the bills are due: enough for every signature before it


def main():
    net = bf.Testnet()
    ana, ben, carla, runner, customer, stranger, steel, truck, mine = (Keypair.random() for _ in range(9))
    for group in ((ana, ben, carla, runner, customer), (stranger, steel, truck, mine)):
        net.fund(*group)
    wasm = (HERE.parents[1] / "wasm/bankfile.wasm").read_bytes()
    buyer = Payouts.create(wasm, "Buyer", os.urandom(32), runner, [ana, ben, carla])
    ore = Payouts.create(wasm, "Ore Ltd", os.urandom(32), runner, [ana, ben, carla])
    relay = net.deploy(runner, (HERE.parents[1] / "relay/relay.wasm").read_bytes(), [])[1]
    print("buyer", buyer.contract, "\nore", ore.contract, "\nrelay", relay)
    buyer.link("Steel", steel, carla)
    ore.link("Mine", mine, carla)
    print("allowed", buyer.allow_set_aside("Steel", 8 * LUMEN, ana, ben))
    due = int(time.time()) + SOON

    def approved(company, supplier, reference, amount, who):
        payee = company._payee(supplier)
        line = {
            "keys": [company._key(supplier, reference)],
            "seq": 1,
            "payee_hash": payee,
            "amount": amount,
            "due": due,
        }
        root, lines = bf.seal([line], {payee: who.public_key}, company.token)
        plan = Plan(root, lines, amount, due + 86400)
        for person in (ana, ben):
            print("approved", reference, company.approve(plan, person))
        return plan

    bill = approved(buyer, "Steel", "INV-1", 8 * LUMEN, steel)
    own = approved(ore, "Mine", "INV-9", 3 * LUMEN, mine)
    line = bill.lines[0]
    keys = scval.to_vec([scval.to_bytes(k) for k in line["keys"]])

    def give(to, amount):
        words = [scval.to_bytes(bill.root), bf.line_value(line), scval.to_address(to), scval.to_int128(amount * LUMEN)]
        return buyer._call(steel, "assign_waiting", *words)

    print("Steel pays Ore 5 with the bill, and it waits", give(ore.contract, 5))
    print("Steel pays Truck 2 with it, and it waits", give(truck.public_key, 2))
    asked = [scval.to_address(buyer.contract), scval.to_bytes(line["keys"][0]), scval.to_address(ore.contract)]
    print("locked for Ore before the customer pays:", net.view(runner, relay, "locked", asked))
    print("the customer pays 10", buyer.fund(10 * LUMEN, customer))
    print("one call locks 7", buyer._call(stranger, "lock", scval.to_bytes(bill.root), bf.line_value(line)))
    print("locked for Ore now:", net.view(runner, relay, "locked", asked))
    then = scval.to_vec(
        [
            scval.to_struct(
                {
                    "batch": scval.to_bytes(own.root),
                    "company": scval.to_address(ore.contract),
                    "lines": scval.to_vec([bf.line_value(x) for x in own.lines]),
                }
            )
        ]
    )
    words = [scval.to_address(buyer.contract), keys, then]
    try:
        net.call(stranger, relay, "run", words)
        raise SystemExit("paid before its day")
    except bf.Refused:
        print("refused before the day")
    time.sleep(max(0, due + 15 - time.time()))
    print("a stranger carries it through both companies", net.call(stranger, relay, "run", words)[0])
    print("the buyer pays the rest of the same bill", buyer.pay(bill))
    print(
        "held:",
        {
            n: net.view(runner, buyer.token, "balance", [scval.to_address(a)]) / LUMEN
            for n, a in (("buyer", buyer.contract), ("ore", ore.contract))
        },
    )


if __name__ == "__main__":
    main()
