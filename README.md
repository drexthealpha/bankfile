# BankFile

**No supplier invoice gets paid twice by mistake, or paid to a thief.** BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A contract refuses a paid invoice number and a false account, even when our server is hacked.

![Four ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network and plays itself after one press on **Only watch**. No network? `./start.sh practice`. [online/](online/README.md) makes a page without install.

## Who it is for

**Importers and exporters that already pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) that way in 2025. Such a payment cannot be called back, so the check must come first.

New Haven's schools sent [$5.9 million](https://www.justice.gov/usao-ct/pr/asset-forfeiture-actions-result-more-228-million-returned-victims-2-business-email) to a thief who changed the bus company's bank details. Such e-mail fraud cost [almost $3.05 billion](https://cyberscoop.com/fbi-internet-crime-complaint-center-annual-cybercrime-report/) in 2025.

The clerk uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`: Circle's coins). The network fee for [a payment of two bills](https://stellar.expert/explorer/testnet/tx/c1760e0a3eb4de45392badf6ddcdc257e3425e6116713b20082b3534836d2bba) was 0.016 lumens on the test network.

The supplier list comes from the accounting program as one file (CSV): every private link is ready before the first bill. Approvers and suppliers install nothing: a fingerprint, face or screen lock signs.

## How it stops both

**Paid twice.** The contract remembers every invoice of every supplier, not the file. Remade files and joined invoices cannot get one paid again unless another person agrees.

**Paid to a thief.** An account never paid before? Who ordered names the order, which must be older than the bill. Its contact gets a private link; only that link says where to pay.

**A hacked server.** Approvers sign with a fingerprint, face, screen lock or Varial. The first three work only on the company's own page: a thief's page gets nothing. The contract also wants the key of that page, which is not on the server.

## What is new on Stellar

**Every customer's invoice has its own address on the contract,** new on Stellar since November. **Every payment to a supplier carries its bill's number.**

Of 1011 projects in the [Stellar Ecosystem DB](https://github.com/lumenloop/stellar-ecosystem-db) on 29 December 2026, 20 name invoices or suppliers and none names duplicates (`grep -liE "invoic|supplier" projects/*`). Other contracts can [ask ours](contract/client/README.md): a lender [lent](https://stellar.expert/explorer/testnet/tx/0a9a12b0bcc77ecb459c35ce7a6cc1bc923d29c9e350e6b9e7357d988a3bf413) on an unpaid code, and [could not](https://stellar.expert/explorer/testnet/tx/c67487db356154fe8bd5bbb762f464bd45bfca9e1e4c20fb3a40638e72a1d21e) on a paid one.

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Smart Treasury](https://smarttreasury.io/docs) on Stellar | keeps the invoice number as a private note | pays only addresses on the company's own list |
| [Request Finance](https://www.requestfinance.com/products/accounts-payable), bills in USDC and USDT | its page says nothing about it | approval rules by amount and supplier |
| [Trustpair](https://trustpair.com/?p=2756) | detects duplicates | checks who owns the bank account, for 600+ companies |

## Check it

| Claim | How to check |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/21fc08ccb44f2b97ae6d5d8f6faca66e838c0f26a252336689eeae924acf289e) by [the contract](https://stellar.expert/explorer/testnet/contract/CA6ZCHPNUB6Y2CU4A6M3UXKCIRPKYP6AERMQBLIIXDPR2ARSOP5Q6X4H), [made here](https://stellar.expert/explorer/testnet/tx/f86e26f2da90366b9bb327c832ab91f7613ab09f73a9634c6fb587bd165614df) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/ae2ed776725d4335c13e95516939b847efe96e94fef112dea702f706c233bb6d) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/2a90b103596f87da1f656c7f57f1c6236f50246c5375e2fc03440552ac2b69e9), [amount changed](https://stellar.expert/explorer/testnet/tx/4f894438ce7a207995b11d6bd8c97f6407bdf3d688bae1cc7a202da0c507ce9f), [a thief let in](https://stellar.expert/explorer/testnet/tx/a82e5371b3f852d0d33d437ef71f98b7423075be239df6c357cc41cf7b4bcbf3) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/d3361e3a967a1570c7dbd6f2d24a34a0b3b52d816288ac51527010ddc83b4489) |
| A paid invoice ends at the supplier's bank | `python tests/passkey/run.py CHROME DIR bank` ([more](docs/how-it-works.md#from-coins-to-cash-or-a-bank)) |
| Fingerprints approve, a lost one is replaced, a thief's page gets none | `python tests/passkey/approvers.py` ([paid](https://stellar.expert/explorer/testnet/tx/a5a4dd8b5387b970e506aa40618c293361a414a03f82a06e702438dc720313fc), [paid after](https://stellar.expert/explorer/testnet/tx/7f63226e07e803f79832cff2ed55e6feebcb3f70f02003ec32b713f8f467b35c)) |
| These links match this code | `python3 docs/check_claims.py --ledger` |
| 377 server tests, 87 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks fail in practice mode, 27 also on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

Contract code: `44e9adc5669fc61129662ae7862084a502399b6551db25096b55fa3ede103101`.

## Limits

- Runs on Stellar's test network. [No outside audit](SECURITY.md).
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's bill with no older order must be [paid at your bank](docs/how-it-works.md#what-it-cannot-do).
- Amounts and addresses are public, names and invoices are not.
- Fingerprint wallet: tested with Chrome's test device.
- Reads pain.001 versions 03 to 12.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
