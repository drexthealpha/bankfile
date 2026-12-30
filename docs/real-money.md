# The way to real money

BankFile runs on Stellar's test network today. This is what has to happen before a company puts its own money in, in this order.

| Step | State |
|---|---|
| 1. The same rules in two independent places give the same answers: the contract and the practice ledger, 3000 random steps | done, in every test run |
| 2. Attacks on the whole system fail | done: 91 in practice mode, 36 of them also on the test network. See [tests/attack](../tests/attack/README.md) |
| 3. Anybody can build the contract from its source and get the same file | done: `contract/build.sh` |
| 4. An outside expert checks the contract, and what is found is repaired | not done. No real money before this |
| 5. A bank service that moves real money is tried in place of the test one | not done. The page speaks its standards (SEP-1, SEP-10, SEP-24) |
| 6. The network's name, its servers and the token become settings. Today the test network stands in one file, `server/bankfile/ledger/network.json` | not done, on purpose: nobody can start it with real money by mistake |
| 7. One company starts with three approvers, a small balance and a low limit for one person | not done |

## What a payment costs there

On the test network [a payment of three invoices](https://stellar.expert/explorer/testnet/tx/1ab07ef92af5de97eed1ce0e602d091e779cd76d1059c5cf80db23673225b0d5) cost 0.018 lumens. On the main network the record of a paid bill is kept for 120 days and not 7, so it costs more: about 0.15 lumens for that payment and 0.11 to let its supplier in. That is worked out from the rent, not measured. How: [contract/INTERFACE.md](../contract/INTERFACE.md#limits-and-costs-measured-on-testnet-on-27-and-30-december-2026).
