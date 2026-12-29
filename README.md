# BankFile

**A supplier's invoice number is paid once unless a second person agrees, and only at the address that the supplier signed for.** BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A contract holds to both rules, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network and plays itself after one press on **Only watch**. No network? `./start.sh practice`. [online/](online/README.md) makes a page without install.

## Who it is for

**Importers and exporters that already pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) that way in 2025.

New Haven's schools sent [$5.9 million](https://www.justice.gov/usao-ct/pr/asset-forfeiture-actions-result-more-228-million-returned-victims-2-business-email) to a thief who changed a supplier's bank details. Such e-mail fraud cost [almost $3.05 billion](https://cyberscoop.com/fbi-internet-crime-complaint-center-annual-cybercrime-report/) in 2025.

The clerk uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`: Circle's coins). [A payment of two bills](https://stellar.expert/explorer/testnet/tx/c1760e0a3eb4de45392badf6ddcdc257e3425e6116713b20082b3534836d2bba) cost 0.016 test lumens.

The supplier list comes from the accounting program as one file (CSV): every private link is ready before the first bill. Approvers and suppliers install nothing: a fingerprint, face or screen lock signs.

## How it stops both

**Paid twice.** The contract remembers every invoice of every supplier, not the file. A remade file changes nothing.

**Paid to a thief.** An account never paid before? Who ordered names the order, which must be older than the bill. Its contact gets a private link, and only that says where to pay.

**A hacked server.** Approvers sign with a fingerprint, face, screen lock or Varial, on the company's own page. Its key is not on the server.

## What is new on Stellar

**A signature given on a thief's page pays nothing.** Every approval needs two keys: the approver's wallet, and one that only the company's own page holds. [Here](https://stellar.expert/explorer/testnet/tx/8c5c0cc696ac38402a7c2e537c31ad066b606d8e1cf494a526548f146cd64d9a) an approver's own wallet signed on another page: refused.

**A lender can ask before it lends.** [Its contract](contract/client/README.md) [lent](https://stellar.expert/explorer/testnet/tx/abbfe61e4cb24dfa4855b35885ad7aedf10fcbc01fd5232616da05bdbf56af63) on an approved, unpaid bill. It refused one that was [made up](https://stellar.expert/explorer/testnet/tx/80eaad0097f07fd143feb685f31ec095e370d954281c2b92e7243eb86ddfa9d0) and one that was [paid](https://stellar.expert/explorer/testnet/tx/347ea01b4e4832e23d813c9f38bb03a2b7c919c25b269ee1cb93ab0ca414cb8e).

**Every invoice to a customer has its own address on the contract.**

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Invoisio](https://github.com/Kaylahray/Invoisio) on Stellar | its contract records each invoice once, after a payment made elsewhere. Ours holds the money and refuses to pay | it pays no suppliers |
| [Smart Treasury](https://smarttreasury.io/docs) on Stellar | keeps the number as a private note | pays only addresses on the company's own list |
| [Trustpair](https://trustpair.com/?p=2756) | detects duplicates | checks who owns the bank account, for 600+ companies |

## Check it

| Claim | How to check |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/1c015c1a552f0a01a9921e2b714bfb4e90cac610f7b13816258e563c7749cd07) by [the contract](https://stellar.expert/explorer/testnet/contract/CCR525VYH6B3ISRGKVFDVWZ34SCW6UWMOPARTYVVEWNAIHVQX5RCTY7Q), [made here](https://stellar.expert/explorer/testnet/tx/0c9696a58b2ffe8beee2a1e957a2ff8fb7f5f8a34ebddeca6f3ed1cf0e959b45) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/9d5f9391788ae2a45a6b0de9872945d4caee362bc5651b23bb4582dca1fd5396) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/e2984d9096fae3af8aecf32fa202eb975516eca22ab02a48f117654418037102), [amount changed](https://stellar.expert/explorer/testnet/tx/a4b2fe276c3bef21011bcec8f8747f97a9fea14d8cac1439deb7d29606270a0b), [a thief let in](https://stellar.expert/explorer/testnet/tx/f26ba243ef095e2faf85ada7098e0b342ea1bdd6b83a0927f0a7350fb69c5739) |
| Two approvers took the company's own money out | [60.00, and nothing was left](https://stellar.expert/explorer/testnet/tx/077ec6739318727806e18d7e083b13a4df2dc7c424ac62b982531998e8c2d7b1) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/d3361e3a967a1570c7dbd6f2d24a34a0b3b52d816288ac51527010ddc83b4489) |
| A paid invoice ends at the supplier's bank | `python tests/passkey/run.py CHROME DIR bank` ([more](docs/how-it-works.md#from-coins-to-cash-or-a-bank)) |
| Fingerprints approve, a lost one is replaced, a thief's page gets none | `python tests/passkey/approvers.py`, [with Playwright](docs/for-developers.md#run-the-tests) ([paid](https://stellar.expert/explorer/testnet/tx/2d4736e0143827fe731ba3d6e00709e5b7059ca3ea3b2400bb62587bd17fe0bc), [paid after](https://stellar.expert/explorer/testnet/tx/78b88129a1f4f3aa4ad33383d4e265b7255a7f8609eebcff7dcccaec53653f80)) |
| These links match this code | `python3 docs/check_claims.py --ledger` |
| 380 server tests, 90 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks fail in practice mode, 27 also on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

Contract code: `afe935db011241bb358c9eb6926ea552bfdf713c37d29cdb81b282e409bf812f`.

## Limits

- Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- The same bill under a really different number looks new.
- A colleague who sends the link to a thief lets the thief in.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do), the next one here.
- Amounts and addresses are public, names and invoices are not.
- Fingerprint wallet: tested with Chrome's test device.
- Reads pain.001 versions 03 to 12.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
