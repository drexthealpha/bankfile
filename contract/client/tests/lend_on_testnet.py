"""The lender of the README on Stellar's test network. It asks the company that the main README links to: it lends on a
code that was never paid (made up here), and is refused on a paid invoice. Prints both transactions.

    pip install ./contract/testnet && python contract/client/tests/lend_on_testnet.py"""

import json
import os
from pathlib import Path

from bankfile_client import PASSPHRASE, Refused, Testnet, refusal
from stellar_sdk import Asset, Keypair, scval, xdr

HERE = Path(__file__).resolve().parent
COMPANY = json.loads((HERE.parents[2] / "server/testnet.json").read_text())


def paid_invoice(net):
    """The code of the first invoice in the company's payment, as its event says it."""
    found = net.ask(net.rpc.get_transaction, COMPANY["paid"]["tx"])
    for events in xdr.TransactionMeta.from_xdr(found.result_meta_xdr).v4.operations:
        for event in events.events:
            if scval.to_native(event.body.v0.topics[0]) == "payment":
                return scval.to_native(event.body.v0.data)["keys"][0]
    raise SystemExit("The payment is not on the network any more. Testnet is emptied a few times a year.")


def main():
    net, supplier, owner = Testnet(), Keypair.random(), Keypair.random()
    net.fund(owner, supplier)
    _, lender, _ = net.deploy(owner, (HERE / "lender/lender.wasm").read_bytes(), [])
    lumens = Asset.native().contract_id(PASSPHRASE)
    who = [scval.to_address(owner.public_key), scval.to_address(lender), scval.to_int128(100 * 10**7)]
    net.call(owner, lumens, "transfer", who)

    def ask(invoice):
        words = [scval.to_address(COMPANY["contract"]), scval.to_bytes(invoice), scval.to_address(lumens)]
        return [*words, scval.to_address(supplier.public_key), scval.to_int128(10 * 10**7)]

    paid, unpaid = paid_invoice(net), os.urandom(32)
    lent = net.prepare(net.builder(owner).append_invoke_contract_function_op(lender, "lend", ask(unpaid)).build())
    print("lender", lender)
    print("lent on an unpaid code", net.send(lent, owner)[0])
    try:
        net.view(owner, lender, "lend", ask(paid))
        raise SystemExit("The lender would lend on a paid invoice.")
    except Refused:
        pass
    # The network does not say what a call reads when it fails. It reads what the loan did, with the other invoice.
    reads = xdr.SorobanTransactionData.from_xdr_bytes(
        lent.transaction.soroban_data.to_xdr_bytes().replace(unpaid, paid)
    )
    call = net.builder(owner).append_invoke_contract_function_op(lender, "lend", ask(paid)).set_soroban_data(reads)
    refused, result = net.send(call.build(), owner)
    print("refused on a paid invoice", refused, result.status.value, refusal(result))


if __name__ == "__main__":
    main()
