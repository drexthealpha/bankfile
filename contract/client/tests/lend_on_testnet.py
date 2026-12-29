"""The lender of the README on Stellar's test network, with a company of its own. It lends on a bill that two people
approved, and is refused on one that somebody made up and on a paid one. Then the company takes the rest of its money
out. Prints every transaction.

    pip install ./contract/testnet && python contract/client/tests/lend_on_testnet.py"""

import os
from pathlib import Path

from bankfile_client import PASSPHRASE, Testnet, line_value, refusal
from payouts import Payouts, Refused
from stellar_sdk import Asset, Keypair, scval, xdr

HERE = Path(__file__).resolve().parent
LUMEN = 10**7


def main():
    net = Testnet()
    ana, ben, carla, runner, supplier, owner, own = (Keypair.random() for _ in range(7))
    net.fund(ana, ben, carla, runner, supplier, owner, own)
    wasm = (HERE.parents[1] / "wasm/bankfile.wasm").read_bytes()
    company = Payouts.create(wasm, "A company", os.urandom(32), runner, [ana, ben, carla])
    print("company", company.contract)
    company.fund(100 * LUMEN, runner)
    company.link("supplier", supplier, carla)
    _, lender, _ = net.deploy(owner, (HERE / "lender/lender.wasm").read_bytes(), [])
    print("lender", lender)
    lumens = Asset.native().contract_id(PASSPHRASE)
    who = [scval.to_address(owner.public_key), scval.to_address(lender), scval.to_int128(100 * LUMEN)]
    net.call(owner, lumens, "transfer", who)

    def ask(plan, line):
        words = [scval.to_address(company.contract), scval.to_bytes(plan.root), line_value(line)]
        return [*words, scval.to_address(lumens), scval.to_int128(10 * LUMEN)]

    plan = company.plan([("supplier", "INV-1", 40 * LUMEN)])
    bill, made_up = plan.lines[0], plan.lines[0] | {"keys": [os.urandom(32)]}
    company.approve(plan, ana)
    company.approve(plan, ben)
    lent = net.prepare(net.builder(owner).append_invoke_contract_function_op(lender, "lend", ask(plan, bill)).build())
    print("lent on an approved bill", net.send(lent, owner)[0])

    def refused(line):
        # The network does not say what a call reads when it fails. It reads what the loan did, with the other code.
        raw = lent.transaction.soroban_data.to_xdr_bytes()
        reads = xdr.SorobanTransactionData.from_xdr_bytes(raw.replace(bill["keys"][0], line["keys"][0]))
        call = net.builder(owner).append_invoke_contract_function_op(lender, "lend", ask(plan, line))
        tx, result = net.send(call.set_soroban_data(reads).build(), owner)
        return tx, result.status.value, refusal(result)

    print("refused on a bill that somebody made up", *refused(made_up))
    print("the company pays the bill", company.pay(plan))
    print("refused on a paid bill", *refused(bill))

    company.link("the company itself", own, carla)
    rest = company.balance()
    out = company.plan([("the company itself", "OUT-1", rest)])
    company.approve(out, ana)
    try:
        company.pay(out)
        raise SystemExit("One person took the money out alone.")
    except Refused as no:
        print("one approver alone:", no.name)
    company.approve(out, ben)
    print(f"the company takes its {rest / LUMEN:.2f} out", company.pay(out), "left:", company.balance())


if __name__ == "__main__":
    main()
