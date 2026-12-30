# BankFile

**Approve one bill, and it pays a whole chain.** Your supplier pays its own suppliers with parts of the bill that you approved, and the money for them is set aside at once.

BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A bill is paid twice only if a second person agrees, and only at the address that the supplier signed for. A contract holds to that, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL; Mac: not tried).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network. Press **Only watch**. Offline: `./start.sh practice`. [Without install](online/README.md).

**Check every claim with one command:** `./start.sh check`. It prints ok or FAIL, in 8 minutes.

## Two new ideas

**An approved bill is money for the supplier.** With a bill of 40 a supplier paid [25 to one seller](https://stellar.expert/explorer/testnet/tx/44308eaafcc11c9de1000dd1770051b1dd6634d0d20a498c6ac713d6d99f5e3d) and [10 to another](https://stellar.expert/explorer/testnet/tx/63e587997eb1b742500c9c9fff9091f64c134a52259ea4bdcab6cf3c895ac276). [16, where 15 was left](https://stellar.expert/explorer/testnet/tx/135c6a37e0037a28c481d62b3df32129b60b32654a481ce4c5d667e4a4054198), was refused. Then the company [paid the bill](https://stellar.expert/explorer/testnet/tx/426bd31b823e5625e6ed7cbdecb6869c9a9904b0e6a3d6daa14681f081bfd5b1): 25, 10, and 5 to the supplier. The money for each part is set aside: the company cannot cancel it or [take it out](https://stellar.expert/explorer/testnet/tx/6a4f9829d2c7bfa364bba8f03f23457b749ebbdbe18af0c079577cbc54f146d1). Nobody lends or earns interest. [Your contract can take bills too](contract/client/README.md).

In [Airswift's contract](https://github.com/airswiftio/scf) an invoice can be split too, but nothing is set aside until the buyer pays in. With [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState) investors pay early. Here the bill itself pays.

**A signature given on a thief's page pays nothing.** An approval needs the approver's wallet and the key of the company's own page. [Here](https://stellar.expert/explorer/testnet/tx/70dbbe99d76475dea76d3a355acc326197fa7c68f7d2086cc0715f794cda3766) an approver signed on another page: refused.

## Who it is for

**Importers and exporters that pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) this way in 2025.

In April 2026 [a valve maker in Pune](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid 5.6 million rupees to a thief after a false email with new bank details for its supplier in China. The police got all of it back. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and has got $5.62 million back. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/95ef2af7454dd20aa0578e6142171bf17616453c1718fcc7fa28ec69cc1a2e5e) cost 0.019 test lumens.
- **Approvers and suppliers** need no app: a key in the browser is enough ([paid](https://stellar.expert/explorer/testnet/tx/2ff78cf767016fb71c4ec1bcd53b639fdcaf6242fa2db7d8cda60816dfa5a0ba), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/83cbd82426ab8ce25f20f10017b395d9e1ab6957e724cb0679d43af85a9b5e57)).
- **The supplier** can be paid sooner. For a bill approved for a later day it [offers to take less](https://stellar.expert/explorer/testnet/tx/8b861d29de9324e6abf9c56c06930490f9e01c2e0c39f1051175073993793883), an approver [pays](https://stellar.expert/explorer/testnet/tx/0b38dbc7b7b902a6c34994fa5678f4c1be22d5536d6887eff4ba76b738651983), and the company keeps the rest.

## How it stops both

The contract remembers every invoice, not the file. Only a private link, sent to the contact of an older order, says where a new account is paid.

## Compared with others

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Invoisio](https://github.com/Kaylahray/Invoisio) on Stellar | records each invoice once, after it was paid elsewhere | it pays no suppliers |
| [Smart Treasury](https://smarttreasury.io/docs) on Stellar | keeps the number as a private note | pays only addresses on the company's list |

## Check it

`./start.sh check` runs all of this:

| Claim | See it yourself |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/95ef2af7454dd20aa0578e6142171bf17616453c1718fcc7fa28ec69cc1a2e5e) by [the contract](https://stellar.expert/explorer/testnet/contract/CAF2MWHVS3EMHIPBCO4OQIKYBJQJWASFSPVE7IP7MOXHRDU6GRXMAWOI), [made here](https://stellar.expert/explorer/testnet/tx/8bfcd5c8a3d04b8d212fe3b9f066d5eb062afdf90d150b77435253f025ef06ef) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/4f23c6a6298f7979a498cfdd918d51ad07fddd5cd85e587c843809be74c881eb) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/271700cffe841a0d9f56e044def228ec4722d72fe25ba0a336c462dd747543d7), [amount changed](https://stellar.expert/explorer/testnet/tx/39d70273ed8dc16965fa995133cee5f5e2d333e2a9d29d83ce2ea24009e01b3f), [a thief let in](https://stellar.expert/explorer/testnet/tx/8eab52cec26379648862fba81d10b563e472fe9ffbab35a97ffccca2425e4dd1) |
| Two approvers took the company's own money out | [60.00](https://stellar.expert/explorer/testnet/tx/7d92763efc641db1796206a05a9413cf8a848587c19baf11b7bf57031f509fe0) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/f31eb3e3e1ef90437d43247794ad52692d98d96c36991929980829f2de85e15d) |
| It paid bills that two real accounting systems made | [Tryton](https://stellar.expert/explorer/testnet/tx/eb9de08ceb56b0d91b5d7afcbb38c674f67f4d468d1a5246f067ed9f1463c33e), [Odoo](https://stellar.expert/explorer/testnet/tx/e71df677d6d1f152f6e64f36c6aac5bf78721f97dcbad3d5dc8b084dd276711d) ([how](tests/accounting/README.md)) |
| 392 server tests, 104 contract tests (needs Rust) | `./start.sh test`, `cd contract && cargo test` |
| 88 attacks on the whole system fail | [what they try](tests/attack/README.md) |

[More runs](docs/for-developers.md#run-the-tests): a real wallet extension, a payout to a bank.

Contract code: `a823a3bea913395b055bfd66c0f35db28bcdfac539a9f564731a0c95eb2eb0d3`.

## Limits

- Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- The same bill under a really different number looks new.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do), the next one here.
- Amounts and addresses are public.
- Reads pain.001 versions 03 to 11.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
