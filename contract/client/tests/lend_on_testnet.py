"""The lender of the README on Stellar's test network, with a company of its own. Two people approve a bill, its supplier
signs it over to the lender and gets all of it at once. Nobody can borrow on it again, not from another lender either, and
the company pays the lender. A bill that somebody made up is refused. Then the company takes the rest of its money out.
Prints every transaction.

    pip install ./contract/testnet && python contract/client/tests/lend_on_testnet.py"""

import os
from pathlib import Path

from bankfile_client import PASSPHRASE, Testnet, line_value, refusal, signed_by_source
from payouts import Payouts, Refused
from stellar_sdk import Asset, Keypair, StrKey, scval, xdr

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
    wasm, lumens = (HERE / "lender/lender.wasm").read_bytes(), Asset.native().contract_id(PASSPHRASE)
    lender, other = (net.deploy(owner, wasm, [scval.to_address(company.contract)])[1] for _ in range(2))
    print("lender", lender, "another lender", other)
    for to in (lender, other):
        who = [scval.to_address(owner.public_key), scval.to_address(to), scval.to_int128(100 * LUMEN)]
        net.call(owner, lumens, "transfer", who)

    plan = company.plan([("supplier", "INV-1", 40 * LUMEN)])
    bill, made_up = plan.lines[0], plan.lines[0] | {"keys": [os.urandom(32)]}
    company.approve(plan, ana)
    company.approve(plan, ben)

    def ask(whom, line, signed=False):
        words = [scval.to_address(supplier.public_key), scval.to_bytes(plan.root), line_value(line)]
        auth = [signed_by_source(whom, "lend", words)] if signed else None
        return net.builder(supplier).append_invoke_contract_function_op(whom, "lend", words, auth)

    lent = net.prepare(ask(lender, bill).build())
    print("the supplier got all of an approved bill", net.send(lent, supplier)[0])

    def refused(whom, line):
        # The network does not say what a call reads when it fails. It reads what the loan did, with the other addresses.
        raw = lent.transaction.soroban_data.to_xdr_bytes().replace(bill["keys"][0], line["keys"][0])
        raw = raw.replace(StrKey.decode_contract(lender), StrKey.decode_contract(whom))
        call = ask(whom, line, signed=True).set_soroban_data(xdr.SorobanTransactionData.from_xdr_bytes(raw))
        tx, result = net.send(call.build(), supplier)
        if result.status.value != "FAILED" or refusal(result) != "NothingToAssign":
            raise SystemExit(f"{tx}: not refused as it should be, {refusal(result)}")
        return tx, refusal(result)

    def has(whom):
        return net.view(owner, lumens, "balance", [scval.to_address(whom)]) / LUMEN

    print("refused a second time", *refused(lender, bill))
    print("refused by another lender", *refused(other, bill))
    print("refused on a bill that somebody made up", *refused(lender, made_up))
    before = has(lender)
    print("the company pays the bill", company.pay(plan), "the lender had", before, "and has", has(lender))
    if has(lender) != before + 40:
        raise SystemExit("The lender did not get its money.")
    print("refused on a paid bill", *refused(lender, bill))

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
