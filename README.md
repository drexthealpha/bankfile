# BankFile

**Approve one bill, and it pays a whole chain.** Your supplier pays its own suppliers with parts of the approved bill, and they pay theirs. Your next customer's payment covers them all.

BankFile pays your accounting system's bank file on Stellar and gives back a bank statement. An invoice number is paid twice only if a second person agrees, and only at the address that the supplier signed for, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux or macOS 15 (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network: press **Only watch**. Offline: `./start.sh practice`. [Without install](online/README.md).

**Check every claim:** `./start.sh check`, 10 minutes.

## What is new

**A bill waits for your customer's money, then locks it for the whole chain.** An importer held 270. With a bill of 800, its supplier paid [500](https://stellar.expert/explorer/testnet/tx/c330adaa094fce1c319d1f14e29b52f2a2d150a6bbfa7cf0e21ec8629ba29f32) and [200](https://stellar.expert/explorer/testnet/tx/1f8e2dd3ac6914c27e58a808223af0c0493f9ce78a9b2a3349e1ea4b7cfdbc18), and the first company [paid a third](https://stellar.expert/explorer/testnet/tx/87cbc86137babe7d0c950620d20608df528ebabbe203a6379def718bcd629be5). All waited. [One customer paid](https://stellar.expert/explorer/testnet/tx/c7708e1c22c6a7634e1469f0cbe37b0dc4677199f3ec7bd1c41be8cdc5ef0dfe), and [one call](https://stellar.expert/explorer/testnet/tx/ffaf13bb06ac297e3bbf13f8c9d7992a43787b248dbb5f214dcd2a8ddc52ab1a) locked 700 for the three. A cancel before that ends it all; after it, only locked parts are paid.

**No cent is used twice.** With a bill of 40 a supplier paid [25](https://stellar.expert/explorer/testnet/tx/cda4b11928c3fbb9702d3416070c9b6159c4476c3ab8ceb5c9ac21eb475d4a36) and [10](https://stellar.expert/explorer/testnet/tx/77d0d4ee09e75538521090c4c50997e4e9b837967580bb8a609a56882aa32a63). The first company paid on [15](https://stellar.expert/explorer/testnet/tx/5f076e00ff1c63427f26185f134a638bbf9ea81cfce446b2336bb18d57c27a55). [16, where 15 was left](https://stellar.expert/explorer/testnet/tx/d3ca9d3cadbcf5d9cb8cd08a2a6d1d728aa8aca34ca18b29e5bcec8f3d783146), was refused. One part was paid [alone](https://stellar.expert/explorer/testnet/tx/b81f272851435cdf7f499ee8301bd80325ede2412fe446321ec85f5fc37a0550), then [the rest](https://stellar.expert/explorer/testnet/tx/09342dfb2035fef27d35e6bc5104d6e5e6bb65f37959c5f7c9630f9778bf2ac0). [Your contract can take bills too](contract/client/README.md).

In China [Yunxin and Digipo](https://forklog.com/en/borrowed-creditworthiness/) pass on a claim on the buyer. **Here the money is locked in a contract**, up to a limit that two approvers set, seeing which bills and how many days, and the company [cannot take it out](https://stellar.expert/explorer/testnet/tx/0410f8e2eee44ea2ac044c4be58ea0aa37ab29b27938c19f91a1daa74eebc4b3). Nobody lends.

**Why lock it?** A supplier that cannot buy material stops your order: in a [2019 survey](https://www.thebci.org/static/e5803f73-e3d5-4d78-9efb2f983f25a64d/BCISupplyChainResilienceReportOctober2019SingleLow1.pdf), 24.9% of companies had disruptions that began at a supplier's supplier. The cost: you cannot use locked money before the bill's day.

Refusing a repeated invoice is not new: [Doppel](https://github.com/Timosdev99/doppel-stellar) and [Cubiczan OrbitPay](https://github.com/Cubiczan/cubiczan-orbitpay-stellar) do it in a contract too, and [Invoisio](https://github.com/Kaylahray/Invoisio) after a payment elsewhere. The locked chain is. A supplier can sell its bill for less in [Mai Shago Pay](https://github.com/Sireadell/Mai-shago-pay), [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState). [Airswift](https://github.com/airswiftio/scf) splits it, but holds no money for it before the buyer pays in. [Mandate](https://github.com/Chima30/mandate) limits who is paid and how much. [LedgerHold](https://github.com/FFW-gus/ledgerhold) pays no one further down.

**A signature given on a thief's page pays nothing.** It needs the key of the company's own page too. [Signed on another page](https://stellar.expert/explorer/testnet/tx/3562c43f121cbc9ba29ef2401f7e628df9d2e0f683d0afc81d166f7e5ab67c44): refused.

## Who it is for

**Importers and exporters that pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) in stablecoins in 2025. The IMF calls them ["a tool for paying overseas suppliers"](https://www.imf.org/en/news/articles/2026/06/16/stablecoins-in-nigeria).

[A valve maker in Pune](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid a thief 5.6 million rupees after a false email, and got it back. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and recovered most. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/27abb9ccf74fcc76156f5416b9827121985ad0ca2781428d2ecff6635eef4e2f) cost 0.019 test lumens.
- **Approvers and suppliers** need only a browser ([paid](https://stellar.expert/explorer/testnet/tx/791249c6e0eb795dee30b1b92b5da81c1779586ddc80a34f051a13781cecab5c), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/b6285078009367ea4d133fcbf9acbd7b989b8e2ffdb943758753b79c6fa8076f)).
- **The supplier** can be paid sooner: it [offers less](https://stellar.expert/explorer/testnet/tx/616382447d1c4569e3483637b84a3c35b7cccbfe9be65883bfb5f723640a04a3) and an approver [pays](https://stellar.expert/explorer/testnet/tx/91645f6fa93634e1aba62524db12876b260f92d0021e928b7aacdeee011f170d).

## How it stops both

The contract remembers every invoice. Only a private link, sent to an older order's contact, says where a new account is paid.

[Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready).

## Check it

| Claim | See it |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/27abb9ccf74fcc76156f5416b9827121985ad0ca2781428d2ecff6635eef4e2f) by [the contract](https://stellar.expert/explorer/testnet/contract/CBB6RRYNRXHJ72YT3L5S4QDON7HRG5NCDVFY3WSEPGY66DCKSE3SDJGA), [made here](https://stellar.expert/explorer/testnet/tx/5574aec11b15a6bb17e50e82920d957484902f533618819c45833748d413d9fa) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/9f2791dfee8446186dc8b73708c5024f62828bfd2887e04144f168ceefa25e06), [amount changed](https://stellar.expert/explorer/testnet/tx/ea806c3955251e0ed088efd3acca91b3ce90d8d9d1785a23e4a194fd8c47d1a1), [a thief let in](https://stellar.expert/explorer/testnet/tx/3ac0f38ded8ae9c36bd165f30aa5839a37864b4e0fa2a0c5ada6ab8370c6492d) |
| Two approvers took the company's money out | [60.00](https://stellar.expert/explorer/testnet/tx/a143d2eed8907af5b6ac5fe886a5f76a72fbd064134fbb5ab0ba8b91042d095d) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/ae84c8a237f5545282ca9436b6b36b84a310e2deef7fa1602972faf4bf7407ad) |
| It paid bills from two accounting systems | [Tryton](https://stellar.expert/explorer/testnet/tx/53b635e9afe9d74eb1695cb518a98e986ea1389cfc9e98e9ae1bd93dbceb8721), [Odoo](https://stellar.expert/explorer/testnet/tx/7192a24eb715ce8879d76bae05539464bd14b97b2257e84e72f14d37cc1e9433) ([how](tests/accounting/README.md)) |
| 390 server tests, plus 9 on the test network, and 118 contract tests | `./start.sh test`, `cd contract && cargo test` |
| 92 attacks on the whole system fail | [what they try](tests/attack/README.md) |

Contract code: `9b0a62d473981137701cae88e89a084381f22a4b4c46c260b96d039399609e4d`.

## Limits

- Begun on 22 December 2026. Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- A bill under a really different number looks new.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do).
- Amounts and addresses are public.
- Reads pain.001 versions 03 to 11.

## More

[How it works](docs/how-it-works.md), [For developers](docs/for-developers.md), [Server](server/README.md), [Contract](contract/INTERFACE.md), [Bank files in Python](server/bankfiles/README.md), [Security](SECURITY.md), [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
