# BankFile

**No supplier invoice gets paid twice by mistake, or paid to a thief.** BankFile pays the bank file of your accounting system on Stellar, and answers with the bank statement that it reads. A contract refuses a second payment and a false account, even when our server is hacked.

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network. No network? `./start.sh practice`. [online/](online/README.md) makes a page without install.

![Steel Ltd is paid once, four cheats are refused](docs/demo.png)

## Who it is for

Companies that pay suppliers from a list and want digital dollars or euros. The clerk uploads the usual file (pain.001, CSV, Excel). `BANKFILE_ASSET=USDC` or `EURC` uses Circle's coins.

Approvers and suppliers install nothing: a fingerprint signs. They send USDC to their bank through Stellar's test service (10 at most).

## How it stops both

**Paid twice.** The contract remembers every invoice of every supplier, not the file. Remade files and joined invoices cannot get one paid again unless another person agrees. Our server keeps a supplier's accounts together, and holds a known number when name or amount is close.

**Paid to a thief.** An account never paid before? Who ordered says which order the bill is for. It must be older than the bill (server and page check). Its contact gets a private link, and only the link says where to pay.

**A hacked server.** Approvers sign with a fingerprint or Varial. The contract also wants the key of the company's page, which comes from another address than the server.

## What is new on Stellar

Of 1008 projects in the [Stellar Ecosystem DB](https://github.com/lumenloop/stellar-ecosystem-db) (December 2026), 17 name invoices or suppliers. None names duplicates. Our contract remembers each paid invoice, and theirs can [ask it](contract/client/README.md): a lender [lent](https://stellar.expert/explorer/testnet/tx/cad6fde532c06c4e6d5dd0b0fc693719d33506ee2a9045d8d17039c244e7632f) on an unpaid code, and [could not](https://stellar.expert/explorer/testnet/tx/d8b1922e7cefb8269bd5a62efe6607f96c63d9557e57bbcd7c46e25a414d10d2) on a paid one.

Stellar's own [open-source payout platform](https://github.com/stellar/stellar-disbursement-platform-backend) [starts with](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/getting-started) Docker, Go, jq and a wizard. BankFile: one command.

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Smart Treasury](https://smarttreasury.io/docs) on Stellar | keeps the invoice number as a private note | pays only addresses on the company's own list |
| [Trustpair](https://trustpair.com/?p=2756) | detects duplicates | checks who owns the bank account |
| [Wise](https://wise.com/gb/blog/duplicate-payments) | advises how to look | [compares the name](https://docs.wise.com/guides/product/send-money/recipients/recipient-verification) |

Not new: two approvers, limits, [bank files on a ledger](https://github.com/radynamics/DalliPay).

Paid 3 to 5 seconds after signing. Three invoices: about 0.15 real lumens ([worked out](contract/INTERFACE.md)).

## Check it

| Claim | How to check |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/35b345cdde365fe5ad13af252616f3af16761023c2f94ddb8de217609ccfd6e3) by [the contract](https://stellar.expert/explorer/testnet/contract/CBQNDX556ACKC4FUXMLENPEYDCCONIZEOCEJMZW2TIH2Y7EGSSSI52LN), [made here](https://stellar.expert/explorer/testnet/tx/10dadeca21a951bbd775a596e22e60f97c5505e851e3c2917be91a732372fbc5) |
| It was paid by a customer | [the customer's payment](https://stellar.expert/explorer/testnet/tx/8e3b6bad58d5791b4691b90f7eacc9bf1247fba1f6e6fceeb213d644287cec19) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/2a8279d88fe03e4deec4ed063f478d90bf1a40b67031e718663d1d133ef0eb86), [amount changed](https://stellar.expert/explorer/testnet/tx/10c24c0c00abdcb71415d288a76b9e2c1122d31278b858f592266c2de36dceb9), [a thief let in](https://stellar.expert/explorer/testnet/tx/09507a8e8c0f70444609276c3ed828e0a2c26df4bd549365730ff188977d1ed5) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/00cc98e99e93d8386484417c566abc5f9d794abdc9c8c8a759ab5fbfce1e1b32) |
| A paid invoice ends at the supplier's bank | `python tests/passkey/run.py CHROME DIR bank` ([more](docs/how-it-works.md#from-coins-to-cash-or-a-bank)) |
| These links match this code | `python3 docs/check_claims.py --ledger` |
| 333 server tests, 86 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks fail in practice mode, 27 of them also on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

Contract code: `ec54604aa9334224dc79c1164c21318362aa428240c3ec3fb77bcf3547f5b3d7`.

## Limits

- **Test money only.** No outside expert has checked it.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's bill without an older order is [not paid](docs/how-it-works.md#what-it-cannot-do).
- Amounts and addresses are public, names and invoices are not. A fingerprint wallet's address [names nobody](docs/how-it-works.md). Salaries are refused.
- Fingerprint wallet: tested without a real finger.
- Dollars and euros [start together](server/README.md), as two accounts. Reads pain.001 versions 03 to 12.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
