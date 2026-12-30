# BankFile

**A supplier's invoice number is paid once unless a second person agrees, and only at the address that the supplier signed for.** BankFile pays your accounting system's bank file on Stellar, and answers with the bank statement it reads. A contract holds to both rules, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network and plays itself after one press on **Only watch**. No network? `./start.sh practice`. [Without install](online/README.md).

## Who it is for

**Importers and exporters that already pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) this way in 2025, at home and abroad.

In December 2026 [Sioux Falls](https://www.siouxfalls.gov/news/2026/12/23/20261223-fraud) paid a thief who had changed a vendor's bank details. New Haven's schools lost [$5.9 million](https://www.justice.gov/usao-ct/pr/asset-forfeiture-actions-result-more-228-million-returned-victims-2-business-email) too. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/3f61b4e389366f4a4137a0f46c66155623ab1e3cd13dae275b5511569ae9f95a) cost 0.018 test lumens.
- **The supplier** installs nothing. For a bill that is approved for a later day it presses "Get paid now" and [offers to take less](https://stellar.expert/explorer/testnet/tx/afb2706b5d6f09e9927a23eecfadf797acde7584d27c5873a549aeb3eaed0327). One approver [pays](https://stellar.expert/explorer/testnet/tx/25a61fc1c43cbd803d82d22b2afc7269dd82c13289cbd49780388387659b2735), and the company saves the rest.
- **Its own supplier** [is paid with that bill](https://stellar.expert/explorer/testnet/tx/dc449653c9453b394ff6401c1f0ff798deb9787fd0ba14ff155b27d65ab58122), at full value.

## How it stops both

**Paid twice.** The contract remembers every invoice, not the file.

**Paid to a thief.** A new account? Who ordered names the order, older than the bill. Only a private link to its contact says where to pay.

**A hacked server.** Approvers sign on the company's page. Its key is not on the server.

## What is new on Stellar

**A signature given on a thief's page pays nothing.** An approval needs the approver's wallet and the key of the company's own page. [Here](https://stellar.expert/explorer/testnet/tx/e79d0fe7242219cee986cbdbee8db87a59fd8a498964bcafb910ccece2c84cfe) an approver signed on another page: refused.

**A supplier can pay with an approved bill, once.** [A second time](https://stellar.expert/explorer/testnet/tx/e6fb89a3d284eac5b84fb9a4c8938798ce78a37117627fea833a0423b4907105) and [at another seller](https://stellar.expert/explorer/testnet/tx/8efca120ea1a304d57a6bcba97c23651192fe88df39e0d1e683468635447cc4f) it is refused. The company [pays its new owner](https://stellar.expert/explorer/testnet/tx/39e256daf1bdf34ea2815604d40c1c3bf2f480d1c32e3d8c7e2a57408f0675f5), also after a cancel. Nobody lends or earns interest. [Your contract can take bills too](contract/client/README.md). [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState) let investors fund an invoice.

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
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/3f61b4e389366f4a4137a0f46c66155623ab1e3cd13dae275b5511569ae9f95a) by [the contract](https://stellar.expert/explorer/testnet/contract/CDVYP6CCWDAGGQHZGOPBC4YGPYFC3RXYTYBPCSAVQRW2X4Z76Q36CD5E), [made here](https://stellar.expert/explorer/testnet/tx/61a6f44c1bcbebf65a8548434b4f7081d026286d6b038385623d8803125fba6b) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/c0e1dda7085b57c6d42fdffe5d79edd5cf4efb7e8241be2ff16fe505c70d8747) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/38eb55b3253a2dda92fd0678328617c23088ae9e4592e4d112082f4ea6f9b2e1), [amount changed](https://stellar.expert/explorer/testnet/tx/ea1a9fbf6874129aa41cff6f26bdcd30a8c3205513c2afb226dd4c46be8f2cce), [a thief let in](https://stellar.expert/explorer/testnet/tx/b555488c802e4ef41949d3a1b4266eb515e28e3f9e736c6ae4429f6589cb458b) |
| Two approvers took the company's own money out | [60.00, and nothing was left](https://stellar.expert/explorer/testnet/tx/e5f171506640c7aa521dd99e3b4952b7d7cc03bc413e45d0744377aabbb36ea7) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/d3361e3a967a1570c7dbd6f2d24a34a0b3b52d816288ac51527010ddc83b4489) |
| A paid invoice ends at the supplier's bank | `python tests/passkey/run.py CHROME DIR bank` ([more](docs/how-it-works.md#from-coins-to-cash-or-a-bank)) |
| Fingerprints approve, a lost one is replaced, a thief's page gets none | `python tests/passkey/approvers.py` ([paid](https://stellar.expert/explorer/testnet/tx/b0d4582bfb70fe5ecb7dd495fdeda4eba4cfdd7fac2a9ef48933c4cc961df1a6), [paid after](https://stellar.expert/explorer/testnet/tx/44bd6d2744ad4354c5b8c5fbf8554f84d3145cfda1ab0a01f83211db10bee900)) |
| These links match this code | `python3 docs/check_claims.py --ledger` |
| 388 server tests, 97 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks fail in practice mode, 27 on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

Contract code: `795d77be050a9dd7d1b5179926ccef18e5b6ce062c225d82328981163fe6f550`.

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
