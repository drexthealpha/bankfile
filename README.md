# BankFile

**No supplier invoice gets paid twice by mistake, or paid to a thief.** BankFile pays the bank file of your accounting system on Stellar, and answers with the bank statement that it reads. A contract refuses a second payment and a false account, even when our server is hacked.

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none needed. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network. No network? `./start.sh practice`. Nothing to install: [online/](online/README.md) makes one page that runs the demo.

![The end of the demo: Steel Ltd is paid once, and the contract refused four ways to cheat](docs/demo.png)

## Who it is for

Companies that pay suppliers from a list and want digital dollars or euros. The clerk uploads the usual file (pain.001, CSV or Excel). `BANKFILE_ASSET=USDC` or `EURC` uses Circle's coins; the demo has a test euro.

## How it stops both

**Paid twice.** The contract remembers every invoice, not the file. Remade files and joined invoices cannot get one paid again, unless a second person agrees.

**Paid to a thief.** An account that was never paid before? The colleague who ordered says which order the bill is for. That order must be older than the bill. A private link then goes to its contact. Only who has the link can say where to pay.

**A hacked server.** Approvers sign with their own wallet (Varial, formerly Freighter). The contract also wants the key of the company's page, which comes from another address than the server. A signature from any other page is worth nothing.

## What exists already

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Trustpair](https://trustpair.com/?p=2756) | detects duplicates | checks who owns the bank account |
| [Wise](https://wise.com/gb/blog/duplicate-payments) | advises how to look for them | [compares the name](https://docs.wise.com/guides/product/send-money/recipients/recipient-verification); the payer may go on |
| [DalliPay](https://github.com/radynamics/DalliPay), bank files on other ledgers | says nothing about it | says nothing about it |

Known parts: two approvers, limits, warnings, bank files on a ledger. New here: a contract keeps both promises for each invoice, not a server.

Measured on 27 December 2026: paid 3 to 5 seconds after signing. That transaction paid three invoices for 0.011 lumens; letting a supplier in cost 0.008. On the real network records live longer: about 0.15 and 0.11, [worked out](contract/INTERFACE.md). Buying digital euros is not counted.

## Check it yourself

| Claim | How to check |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/35b345cdde365fe5ad13af252616f3af16761023c2f94ddb8de217609ccfd6e3) by [the contract](https://stellar.expert/explorer/testnet/contract/CBQNDX556ACKC4FUXMLENPEYDCCONIZEOCEJMZW2TIH2Y7EGSSSI52LN), [made here](https://stellar.expert/explorer/testnet/tx/10dadeca21a951bbd775a596e22e60f97c5505e851e3c2917be91a732372fbc5) |
| It was paid by a customer | [the customer's payment](https://stellar.expert/explorer/testnet/tx/8e3b6bad58d5791b4691b90f7eacc9bf1247fba1f6e6fceeb213d644287cec19) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/2a8279d88fe03e4deec4ed063f478d90bf1a40b67031e718663d1d133ef0eb86), [amount changed](https://stellar.expert/explorer/testnet/tx/10c24c0c00abdcb71415d288a76b9e2c1122d31278b858f592266c2de36dceb9), [a thief let in](https://stellar.expert/explorer/testnet/tx/09507a8e8c0f70444609276c3ed828e0a2c26df4bd549365730ff188977d1ed5) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/00cc98e99e93d8386484417c566abc5f9d794abdc9c8c8a759ab5fbfce1e1b32) |
| These links are real and match this code | `python3 docs/check_claims.py --ledger` |
| 309 server tests, 85 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks fail in practice mode, 27 of them also on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

Contract code: `ec54604aa9334224dc79c1164c21318362aa428240c3ec3fb77bcf3547f5b3d7`.

Stellar empties its test network a few times a year.

## Build on it

[Bank files and statements](server/bankfiles/README.md) in Python, and [the pay-once contract](contract/client/README.md) from your own contract or script.

## Limits

- **Test money only.** No outside security expert has checked this code.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier is paid only when somebody wrote the order down before the bill came. Forgot it? Pay that bill at your bank.
- Amounts and addresses are public on the ledger, for salaries too.
- The fingerprint wallet was tested without a real finger.
- One company, one currency. It reads pain.001 versions 03 to 12.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
