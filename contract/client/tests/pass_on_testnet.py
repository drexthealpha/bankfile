"""The seller of the README on Stellar's test network, with a company of its own. Two people approve a bill, and its supplier
pays two sellers with parts of it. One of them pays a third company with its part. More than what is left is refused, and so is a bill that somebody made up. The company
pays each seller its part. Then it takes the rest of its money out. Prints every transaction.

    pip install ./contract/testnet && python contract/client/tests/pass_on_testnet.py"""

import os
from pathlib import Path

from bankfile_client import PASSPHRASE, Testnet, line_value, refusal, signed_by_source
from payouts import Payouts, Refused
from stellar_sdk import Asset, Keypair, StrKey, scval, xdr

HERE = Path(__file__).resolve().parent
LUMEN = 10**7


def main():
    net = Testnet()
    ana, ben, carla, runner, supplier, owner, second, mine, own = (Keypair.random() for _ in range(9))
    net.fund(ana, ben, carla, runner, supplier, owner, second, mine, own)
    wasm = (HERE.parents[1] / "wasm/bankfile.wasm").read_bytes()
    company = Payouts.create(wasm, "A company", os.urandom(32), runner, [ana, ben, carla])
    print("company", company.contract)
    company.fund(100 * LUMEN, runner)
    company.link("supplier", supplier, carla)
    print("two approvers let its bills pay others, up to 50", company.allow_set_aside("supplier", 50 * LUMEN, ana, ben))
    wasm, lumens = (HERE / "seller/seller.wasm").read_bytes(), Asset.native().contract_id(PASSPHRASE)
    seller, other = (
        net.deploy(runner, wasm, [scval.to_address(company.contract), scval.to_address(who.public_key)])[1]
        for who in (owner, second)
    )
    print("seller", seller, "another seller", other)

    plan = company.plan([("supplier", "INV-1", 40 * LUMEN)])
    bill, made_up = plan.lines[0], plan.lines[0] | {"keys": [os.urandom(32)]}
    company.approve(plan, ana)
    company.approve(plan, ben)

    def ask(whom, line, amount, signed=False):
        words = [scval.to_address(supplier.public_key), scval.to_uint32(7), scval.to_bytes(plan.root), line_value(line)]
        words.append(scval.to_int128(amount * LUMEN))
        auth = signed_by_source(whom, "pay_order", words)
        owns = scval.to_address((second if whom == other else owner).public_key)  # the seller calls `assign` with it
        inside = signed_by_source(company.contract, "assign", [*words[2:4], owns, words[4]])
        auth.root_invocation.sub_invocations.append(inside.root_invocation)
        return net.builder(supplier).append_invoke_contract_function_op(whom, "pay_order", words, [auth] * signed)

    passed = net.prepare(ask(seller, bill, 25).build())
    print("the supplier paid 25 with an approved bill of 40", net.send(passed, supplier)[0])

    def refused(whom, line, amount, why):
        # The network does not say what a call reads when it fails. It reads what the first one did, with the other addresses.
        raw = passed.transaction.soroban_data.to_xdr_bytes().replace(bill["keys"][0], line["keys"][0])
        raw = raw.replace(StrKey.decode_contract(seller), StrKey.decode_contract(whom))
        if whom == other:
            raw = raw.replace(owner.raw_public_key(), second.raw_public_key())
        call = ask(whom, line, amount, signed=True).set_soroban_data(xdr.SorobanTransactionData.from_xdr_bytes(raw))
        tx, result = net.send(call.build(), supplier)
        if result.status.value != "FAILED" or refusal(result) != why:
            raise SystemExit(f"{tx}: not refused as it should be, {refusal(result)}")
        return tx, refusal(result)

    def has(whom):
        return net.view(owner, lumens, "balance", [scval.to_address(whom)]) / LUMEN

    print("refused: the same 25 once more", *refused(seller, bill, 25, "BadAmount"))
    print("refused: 16 at another seller, where 15 is left", *refused(other, bill, 16, "BadAmount"))
    print("refused: a bill that somebody made up", *refused(seller, made_up, 25, "NothingToAssign"))
    print(
        "the supplier paid another seller 10 with it", net.send(net.prepare(ask(other, bill, 10).build()), supplier)[0]
    )
    keys = scval.to_vec([scval.to_bytes(key) for key in bill["keys"]])
    words = [keys, scval.to_address(owner.public_key), scval.to_address(mine.public_key), scval.to_int128(15 * LUMEN)]
    print("the seller paid a third company 15 with its part", net.call(owner, company.contract, "pass_on", words)[0])
    company.link("the company itself", own, carla)
    everything = company.plan([("the company itself", "OUT-0", company.balance())])
    company.approve(everything, ana)
    company.approve(everything, ben)
    try:
        company.pay(everything)
        raise SystemExit("The company took out the money that is set aside.")
    except Refused as no:
        print("two approvers try to take everything out:", no.name)
    people = [who.public_key for who in (owner, mine, second, supplier)]
    before = [has(who) for who in people]
    print("the third company's part, paid alone", net.call(runner, company.contract, "pay_part", [keys, words[2]])[0])
    print("the company pays the bill", company.pay(plan))
    got = [round(has(who) - was, 7) for who, was in zip(people, before)]
    print("the seller, the third company, the other seller and the supplier got", got)
    if got != [10, 15, 10, 5]:
        raise SystemExit("Somebody did not get the right money.")
    print("refused: a paid bill", *refused(seller, bill, 1, "NothingToAssign"))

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
