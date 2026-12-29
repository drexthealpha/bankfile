# BankFile

**A supplier's invoice number is paid once unless a second person agrees, and only at the address that the supplier signed for.** BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A contract holds to both rules, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network and plays itself after one press on **Only watch**. No network? `./start.sh practice`. [online/](online/README.md) makes a page without install.

## Who it is for

**Importers and exporters that already pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) in such coins in 2025, at home and abroad.

New Haven's schools sent [$5.9 million](https://www.justice.gov/usao-ct/pr/asset-forfeiture-actions-result-more-228-million-returned-victims-2-business-email) to a thief who changed a supplier's bank details. Such e-mail fraud cost [almost $3.05 billion](https://cyberscoop.com/fbi-internet-crime-complaint-center-annual-cybercrime-report/) in 2025.

The clerk uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`: Circle's coins). [A payment of three invoices](https://stellar.expert/explorer/testnet/tx/e623f7b91660ca688b9db857adb9ad5c8f584f356f994610b255403c54265a0c) cost 0.019 test lumens.

The supplier list comes from the accounting program (CSV): every private link is ready before the first bill. Approvers and suppliers install nothing: a fingerprint, face or screen lock signs.

## How it stops both

**Paid twice.** The contract remembers every invoice, not the file.

**Paid to a thief.** An account never paid before? Who ordered names the order, older than the bill. Only a private link to its contact says where to pay.

**A hacked server.** Approvers sign with a fingerprint, face, screen lock or Varial, on the company's page. Its key is not on the server.

## What is new on Stellar

**A signature given on a thief's page pays nothing.** Every approval needs two keys: the approver's wallet and that of the company's own page. [Here](https://stellar.expert/explorer/testnet/tx/4ae2004f986cda96a2d5a9174a1f7d6f5c739461a6794c39254c1f1bd50d0ade) an approver's own wallet signed on another page: refused.

**A bill can be borrowed on once.** The supplier signs an approved bill over to a [lender](contract/client/README.md) and [gets all of it now](https://stellar.expert/explorer/testnet/tx/55bb41843289bc309616d330ada24d06fcf83f663a214027bb44633e2c0d670c). [A second loan](https://stellar.expert/explorer/testnet/tx/38504770a65ea8794533ec76a7c09df80de42682b9e599f786435695a4476a1b) and [another lender's](https://stellar.expert/explorer/testnet/tx/38cdb21ce601fb5a84ec08cf36cb363a185fafb5ea3446c79042eb402dba3116) are refused, and the company [pays the lender](https://stellar.expert/explorer/testnet/tx/ceef6ac206be6ae744527a607c15b4587a03693e34e959d109438400f8b608ea). [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState) let investors fund an invoice. Here its payer approved it.

**Every invoice to a customer has its own address on the contract.**

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) | says nothing about it | [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready) |
| [Invoisio](https://github.com/Kaylahray/Invoisio) on Stellar | records each invoice once, after a payment made elsewhere. Ours refuses to pay | it pays no suppliers |
| [Smart Treasury](https://smarttreasury.io/docs) on Stellar | keeps the number as a private note | pays only addresses on the company's list |
| [Trustpair](https://trustpair.com/?p=2756) | detects duplicates | checks who owns the bank account, for 600+ companies |

## Check it

| Claim | How to check |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/e623f7b91660ca688b9db857adb9ad5c8f584f356f994610b255403c54265a0c) by [the contract](https://stellar.expert/explorer/testnet/contract/CCRDHK4CGBHA5OBLYJVAZSKA3UAN3QWWJDKXCRV6ZYBG7WDRVMWE5FG4), [made here](https://stellar.expert/explorer/testnet/tx/0cfeca20f45eb95e23a89c62b6fb87244af4c77c7afe354e6231c5ef9bac6b1b) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/f6f0ed4e2e56a0446843353c5ae9273a5d73bcc238f5ff7973a5269fb4d7f3e5) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/607dee57068179e209239943ac8c848360812a03f0f83b7c6e861cdf2247e31f), [amount changed](https://stellar.expert/explorer/testnet/tx/e6043d2c84f521c9358ec5d8724b23c0409f0115ce9a9af7ed033ec51d67147d), [a thief let in](https://stellar.expert/explorer/testnet/tx/253a7b1e8fdce261721c1bdbefa1f2984f99c4a5c838f8272f528003c9e7c49d) |
| Two approvers took the company's own money out | [60.00, and nothing was left](https://stellar.expert/explorer/testnet/tx/296756c59103ed774f4f63c15176295de60d810ef9d4ccd617df99629db6bd5b) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/d3361e3a967a1570c7dbd6f2d24a34a0b3b52d816288ac51527010ddc83b4489) |
| A paid invoice ends at the supplier's bank | `python tests/passkey/run.py CHROME DIR bank` ([more](docs/how-it-works.md#from-coins-to-cash-or-a-bank)) |
| Fingerprints approve, a lost one is replaced, a thief's page gets none | `python tests/passkey/approvers.py`, [with Playwright](docs/for-developers.md#run-the-tests) ([paid](https://stellar.expert/explorer/testnet/tx/b0d4582bfb70fe5ecb7dd495fdeda4eba4cfdd7fac2a9ef48933c4cc961df1a6), [paid after](https://stellar.expert/explorer/testnet/tx/44bd6d2744ad4354c5b8c5fbf8554f84d3145cfda1ab0a01f83211db10bee900)) |
| These links match this code | `python3 docs/check_claims.py --ledger` |
| 382 server tests, 92 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks fail in practice mode, 27 also on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

Contract code: `c61e047c37962a706387c94d39074471009df626c3bee87bb9c86a2db9554174`.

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
