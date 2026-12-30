# BankFile

**Approve one bill, and it pays a whole chain.** Your supplier pays its own suppliers with parts of the bill that you approved, and never promises more than it.

BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A bill is paid twice only if a second person agrees, and only at the address that the supplier signed for. A contract holds to that, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL. Mac: not tried yet).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network and plays after one press on **Only watch**. Offline: `./start.sh practice`. [Without install](online/README.md).

**Check every claim with one command:** `./start.sh check`. It prints ok or FAIL for each, in 8 minutes.

## Two new ideas

**An approved bill is money for the supplier.** With a bill of 40 a supplier paid [25 to one seller](https://stellar.expert/explorer/testnet/tx/c0e8388767ef2738677f814ae4eaab16504c27b0ebb665e60dd2de4c4eb80ea8) and [10 to another](https://stellar.expert/explorer/testnet/tx/e3d012d20ad9fb48470aa60081aa85f3a0364eecfec21fef4cc10fc0da1de2e0). [16, where 15 was left](https://stellar.expert/explorer/testnet/tx/c68508b8549cc8fd6b7e70414ffa8a6de8ee215b90ea67b3d38a3716bb161dc1), was refused. Then the company [paid the bill](https://stellar.expert/explorer/testnet/tx/8c7c7a5a5369e29800365eb135ee0e79bbf5885a60793fdb0b17be2b28e17520): 25, 10, and 5 to the supplier. Cancelling does not change that. Nobody lends or earns interest. [Your contract can take bills too](contract/client/README.md). With [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState) investors pay early. Here the bill itself pays.

**A signature given on a thief's page pays nothing.** An approval needs the approver's wallet and the key of the company's own page. [Here](https://stellar.expert/explorer/testnet/tx/9a2ee61c1b51668ba2311cfad55e32ea9c97eff890f1c618ecce961c0d96a676) an approver signed on another page: refused.

## Who it is for

**Importers and exporters that already pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) this way in 2025.

In April 2026 [a valve maker in Pune](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid 5.6 million rupees to a thief after a false email with new bank details for its supplier in China. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and has got $5.62 million back. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/de4bacda3d25457b79cefb0797f54f4beee905dfd27fad380b75756d311b8f9f) cost 0.019 test lumens.
- **Approvers and suppliers** need no app, account or fingerprint: a key in the browser is enough ([paid](https://stellar.expert/explorer/testnet/tx/bba46f95419b9736546639619ec5de3a539538aead13907eb369b540edfb4508), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/0f268ce6c35eef9c0d99a2f6541acb80f84241a04f1ad763a78e1af8da0aba5c)).
- **The supplier** can be paid sooner. For a bill approved for a later day it [offers to take less](https://stellar.expert/explorer/testnet/tx/0e203eeb38ea717b9ad2e92bba5fbc3f58c803ad8e6ada11be39125e44956b69), an approver [pays](https://stellar.expert/explorer/testnet/tx/5844e4fdfe8f307267cff1d34f3d43086ecb8eba6215d533bf8a1e1b376f83ad), and the company keeps the rest.

## How it stops both

The contract remembers every invoice, not the file. For a new account, who ordered names the older order, and only a private link to its contact says where to pay.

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
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/de4bacda3d25457b79cefb0797f54f4beee905dfd27fad380b75756d311b8f9f) by [the contract](https://stellar.expert/explorer/testnet/contract/CCFU7HHSVEXI45RPKMKXV2NRD745KSATIXKTXXJPMELZJRNPIPIMBUOH), [made here](https://stellar.expert/explorer/testnet/tx/edc3e58837bed729e124b2cfd0fabae4c6dcd2689ffd0563ff15756e2dffbc07) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/bf2ff9b3282a3f6eb0fa7eb2adc9bd43f5b6da6fd350443ca858e2bf334fdf7b) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/d1c63e49206c0dc78f858207330bb02f6b104985ba2170832d15dd5d168b89b1), [amount changed](https://stellar.expert/explorer/testnet/tx/b585674bce077acd36cfe90bdcd10d9b67a0bdc9a6feca9dc5fa4b3cecbf20d8), [a thief let in](https://stellar.expert/explorer/testnet/tx/d4cc05dff413959006d6d609f8f78ddd679e1cc9bf7e8213ea6ec37a4f20b0cd) |
| Two approvers took the company's own money out | [60.00](https://stellar.expert/explorer/testnet/tx/646e7cd4a4b7bf4a3e33c39ff20dc35b363e3962caf1f9f1e9619a2b9be0e837) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/b2bb01ccf2cabcbc18b033e228dcf0d5b32f36fa92c2d7102cabd6cdac93578b) |
| It paid bills that two real accounting systems made | [Tryton](https://stellar.expert/explorer/testnet/tx/ac1fe8d7e3e2f6caac0b0a2263321b099e01cc4cf522b4f755c1b08efe15179f), [Odoo](https://stellar.expert/explorer/testnet/tx/a491f831fd7549814eef14d874847124b2481a20a8dc5dab84166084a5cdeaa4) ([how](tests/accounting/README.md)) |
| 392 server tests, 101 contract tests (needs Rust) | `./start.sh test`, `cd contract && cargo test` |
| 88 attacks on the whole system fail | [what they try](tests/attack/README.md) |

[More runs](docs/for-developers.md#run-the-tests): fingerprints, a real wallet extension, a payout to a bank.

Contract code: `6f54e931fa3aa96b2c8bba1ce23a6150dd5fff3481e0f08680d37bcdcdba32b7`.

## Limits

- Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- The same bill under a really different number looks new.
- A colleague who sends the link to a thief lets the thief in.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do), the next one here.
- Amounts and addresses are public, names and invoices are not.
- Fingerprint wallet: tested with Chrome's test device.
- Reads pain.001 versions 03 to 11.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
