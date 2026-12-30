# BankFile

**A supplier's invoice number is paid once unless a second person agrees, and only at the address that the supplier signed for.** BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A contract holds to both rules, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network and plays itself after one press on **Only watch**. No network? `./start.sh practice`. [Without install](online/README.md).

**Check every claim with one command:** `./start.sh check`. It prints ok or FAIL for each, in about 8 minutes. No account, wallet or fingerprint.

## Two new ideas

**A signature given on a thief's page pays nothing.** An approval needs the approver's wallet and the key of the company's own page. [Here](https://stellar.expert/explorer/testnet/tx/e0cd2499e27591cfed0ccfe118efdbfaec00f2f603c76b364f1ca3e8f492ff26) an approver signed on another page: refused.

**A supplier can [pay with an approved bill](https://stellar.expert/explorer/testnet/tx/2c4ee97e42ae7087ee9235d2033e64cd523a255933f052cb6f36ef0a78bc7938), once.** [A second time](https://stellar.expert/explorer/testnet/tx/3a02074b644ba5c098d13159285f93d5a90b35faef52c1d3cc2af78325bc9bfd) and [at another seller](https://stellar.expert/explorer/testnet/tx/aa6f79146c517580b3e3987f045381c160ccf81b8ce21074e747643ac2ef3444) it is refused. The company [pays its new owner](https://stellar.expert/explorer/testnet/tx/8d650c1446a307268519c8a77a2fefc8d492a40c493131bdeb9b3c76e290f4bc), also when the approval is cancelled, an approver leaves or the supplier moves. Nobody lends, and nobody earns interest. [Your contract can take bills too](contract/client/README.md). With [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState) investors pay an invoice early. Here the bill itself pays, in full.

## Who it is for

**Importers and exporters that already pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) this way in 2025.

In December 2026 [Sioux Falls](https://www.siouxfalls.gov/news/2026/12/23/20261223-fraud) paid a thief who changed a vendor's bank details. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and had to get the money back: $5.62 million so far. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/3b0769777ca54ee942deb9c40b72f7fc69b07eef2ad98bf3a1f55b357ebdef23) cost 0.018 test lumens.
- **Approvers and suppliers** need no app, account or fingerprint: a key in the browser is enough ([paid](https://stellar.expert/explorer/testnet/tx/c6c4ec12be0d0c70749a6fb86c9eafd25e9aec7f8deb0806301852a3727b0512), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/f991cc831c585f0b8f63cbad2fdaa24cd24b6d1195620f6d26653b932b15fea6)). A fingerprint or an own wallet works too.
- **The supplier** can be paid sooner. For a bill that is approved for a later day it presses "Get paid now" and [offers to take less](https://stellar.expert/explorer/testnet/tx/dc3fc5af27417018c4e03aecee19e73e5c871440e8425e9ab54cd540ac7854dd). One approver [pays](https://stellar.expert/explorer/testnet/tx/912134a36d60cf9e0a686e16a3c71101a6afe620ee8a52e540ec2812531cfa20), and the company saves the rest.

## How it stops both

**Paid twice.** The contract remembers every invoice, not the file.

**Paid to a thief.** A new account? Who ordered names the order, older than the bill. Only a private link to its contact says where to pay.

## Compared with others

**Every invoice to a customer has its own address on the contract.**

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Invoisio](https://github.com/Kaylahray/Invoisio) on Stellar | records each invoice once, after a payment made elsewhere. Ours refuses to pay | it pays no suppliers |
| [Smart Treasury](https://smarttreasury.io/docs) on Stellar | keeps the number as a private note | pays only addresses on the company's list |

## Check it

`./start.sh check` runs all of this:

| Claim | See it yourself |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/3b0769777ca54ee942deb9c40b72f7fc69b07eef2ad98bf3a1f55b357ebdef23) by [the contract](https://stellar.expert/explorer/testnet/contract/CCTKD3OXHUW5GGT4DTO56U72O2KJQOQ64BPGHVZWDGSPIBQ6HTHCBXYC), [made here](https://stellar.expert/explorer/testnet/tx/2cb9478dc9f083601b3bfc1b43e1a846a56cb7218eba4d24cf951c3a6defef1c) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/243271fdf8fe6a9c61667eefe848357cbcd00f9d19df4739cd8c387b7bf7571a) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/c339e140a81f4599f7081b63fa82170bd9908defb341b6be7d13b6fd7d0e7efd), [amount changed](https://stellar.expert/explorer/testnet/tx/18251b9a537714702ed7ef4851ae7fad922e802dee2ac975d389696d5bf0ab98), [a thief let in](https://stellar.expert/explorer/testnet/tx/64a3cd994677d044e67d9ef201027487ef5b80b439a937d1721ec9a0311e773e) |
| Two approvers took the company's own money out | [60.00](https://stellar.expert/explorer/testnet/tx/d348f5bb7ea40b5b6de543ebbfead9b23d4c47bb9cb828d46627fa0db661f8c6) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/d3361e3a967a1570c7dbd6f2d24a34a0b3b52d816288ac51527010ddc83b4489) |
| It paid bills that two real accounting systems made | [Tryton](https://stellar.expert/explorer/testnet/tx/6d9cfb4b05b915b94b9b7e72c29c3ae49a7b6386299b41ea95718eab4a9078cb), [Odoo](https://stellar.expert/explorer/testnet/tx/4c96ecce5fd8af63b9ea49e868307a161fc3c46a1dd85d7bfe54bb1ea3ce1bca) ([how](tests/accounting/README.md)) |
| 391 server tests, 98 contract tests (needs Rust) | `./start.sh test`, `cd contract && cargo test` |
| 87 attacks on the whole system fail | [what they try](tests/attack/README.md) |

[More runs](docs/for-developers.md#run-the-tests): fingerprints, a real wallet extension, a payout to a bank.

Contract code: `a2df9fc096da5ace5fb42c4cc8ef28013ec19340f26386f3247b5e1bd5d3bcf3`.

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
