# BankFile

**Approve one bill, and it pays a whole chain.** Your supplier pays its own suppliers with parts of the approved bill, they pay theirs, and the money is set aside at once.

BankFile pays your accounting system's bank file on Stellar and gives back a bank statement. An invoice number is paid twice only if a second person agrees, and only at the address that the supplier signed for, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux or macOS 15 (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network. Press **Only watch**. Offline: `./start.sh practice`. [Without install](online/README.md).

**Check every claim:** `./start.sh check`, 9 minutes.

## What is new

**An approved bill is money, and it goes on down the chain.** With a bill of 40 a supplier paid [25 to one company](https://stellar.expert/explorer/testnet/tx/35f2d570dcb90aa951963d3f4e758a785586de1ffd564f9e3c8c0c2add6fe0f5) and [10 to another](https://stellar.expert/explorer/testnet/tx/0bf0d468297e58f5210ae44f17ed5b35825e698b4631c8a0b88930a179e4d926). The first paid [15 to a third](https://stellar.expert/explorer/testnet/tx/8902524ae6dbdd2bb6705085ac688bd433ac0f481894081e02404d623b7d0e2e) with its part. [16, where 15 was left](https://stellar.expert/explorer/testnet/tx/79e40b01db6dd5638f24bb5ba1bf8d5550c42b4e0a37384330db43adbb73da0f), was refused. The third was paid [alone](https://stellar.expert/explorer/testnet/tx/1411b441d9b8c5b91958c8b58fe57b807466c2ac7f40e4565c28d4d57b73fb33), then the company [paid the rest](https://stellar.expert/explorer/testnet/tx/1b20408a709673f342b992753d045daf31dd0c18cb5667901eea442127b7abbc). [Your contract can take bills too](contract/client/README.md).

In China [Yunxin and Digipo](https://forklog.com/en/borrowed-creditworthiness/) pay on with a claim on the buyer. **Here the money is locked in a contract**, up to a limit that two approvers set, and the company [cannot take it out](https://stellar.expert/explorer/testnet/tx/5fea419a9c21b16219f3c57a6e4dc13606545d7a4a76c916417015064dd08f0c). Parts count in full, and nobody lends.

**Why lock it?** A supplier that cannot buy material stops your order. In a [2019 survey](https://www.thebci.org/static/e5803f73-e3d5-4d78-9efb2f983f25a64d/BCISupplyChainResilienceReportOctober2019SingleLow1.pdf), 24.9% of companies had disruptions that began at a supplier's supplier. The cost: you cannot use that money before the bill's day.

On Stellar, a supplier can sell its bill for less in [Mai Shago Pay](https://github.com/Sireadell/Mai-shago-pay), [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState). [Airswift](https://github.com/airswiftio/scf) splits it, but sets nothing aside before the buyer pays in. [Mandate](https://github.com/Chima30/mandate) limits who is paid and how much. [LedgerHold](https://github.com/FFW-gus/ledgerhold) refuses an approved payment after the supplier's address changed, and pays no one further down.

**A signature given on a thief's page pays nothing.** An approval needs the approver's wallet and the key of the company's own page. [Signed on another page](https://stellar.expert/explorer/testnet/tx/e6bafa5430bdacd56c4fb2fde6278eff1aa3f82e42c4f9a66a49969c77ea1254): refused.

## Who it is for

**Importers and exporters that pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) in stablecoins in 2025. In Nigeria they became ["a tool for paying overseas suppliers"](https://www.imf.org/en/news/articles/2026/06/16/stablecoins-in-nigeria) (IMF).

[A valve maker in Pune](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid 5.6 million rupees to a thief after a false email, and got it back. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and recovered $5.62 million. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/1ab07ef92af5de97eed1ce0e602d091e779cd76d1059c5cf80db23673225b0d5) cost 0.019 test lumens.
- **Approvers and suppliers** need no app: a key in the browser is enough ([paid](https://stellar.expert/explorer/testnet/tx/e033cb39fa09ce26ec4e134dc7bffef00cd4d44d30c6e1df9cf2307c929d62b4), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/b1ebc78c5399bb7b297b995bad5d848856c191b526826395f7bb9cf7d904467b)).
- **The supplier** can be paid sooner: it [offers to take less](https://stellar.expert/explorer/testnet/tx/32fbb8bcdec890ca9209da5ba3df16f1c29e147f5a282167b223dd0247d952e2) and an approver [pays](https://stellar.expert/explorer/testnet/tx/6fb04fb6177f3cf51f2812f476feb4c1791a5829c5e1d7fa023c071cd269dafe).

## How it stops both

The contract remembers every invoice. Only a private link, sent to an older order's contact, says where a new account is paid.

- [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) says nothing about repeated invoices, and [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready).
- [Invoisio](https://github.com/Kaylahray/Invoisio) records an invoice once, after it was paid elsewhere.
- [Smart Treasury](https://smarttreasury.io/docs) keeps the number as a private note.

## Check it

| Claim | See it |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/1ab07ef92af5de97eed1ce0e602d091e779cd76d1059c5cf80db23673225b0d5) by [the contract](https://stellar.expert/explorer/testnet/contract/CCI2DM42BCP5GJR7UYM4Y5KXGXZEIAZIGGWTDCMBKQAFPE3QPGKAT6DQ), [made here](https://stellar.expert/explorer/testnet/tx/e130951d9e931b8ae71374b9e97ce0bc25fd9e0f3a8bb826e0c352dd9892062a) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/20e52a581e0e3c554a8a16b20848470b000a70cbde4ea6ff0303978b7ab10859) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/c26502a764f5ac51fb7a67f5d95ffb99042437ad10ed8449e41d17493f6988f2), [amount changed](https://stellar.expert/explorer/testnet/tx/5fb21c40d59f2ff605e4a7609091a6d3dcf962bbc29670005cc43b0583384af9), [a thief let in](https://stellar.expert/explorer/testnet/tx/9e1d2f1e7de38be90b6840ffdb842b0281587b53241350d9a3fd9dddee6362c1) |
| Two approvers took the company's money out | [60.00](https://stellar.expert/explorer/testnet/tx/dc9e0bed5397e085c9ccd7989d00a9066c2f3f791267dcfc6ec02fedb3ef6be1) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/b5fb083e09f3f086b18a91109dd84330a1ebf75c088c607cd013fb431fd98493) |
| It paid bills from two accounting systems | [Tryton](https://stellar.expert/explorer/testnet/tx/1a897f889d15e670b6f0fce5434a54f84c142c5e189f8a2c39c2414673e53429), [Odoo](https://stellar.expert/explorer/testnet/tx/2a1ebc6a901598b5dfe543cf3e2e770ce742345ed05466df80924f6cbf580127) ([how](tests/accounting/README.md)) |
| 387 server tests, plus 9 on the test network, and 114 contract tests | `./start.sh test`, `cd contract && cargo test` |
| 91 attacks on the whole system fail | [what they try](tests/attack/README.md) |

[More runs](docs/for-developers.md#run-the-tests).

Contract code: `01161b342c636a3febc4d894a63cd06c9dca5a40a7dd983b6e73a2706e37440a`.

## Limits

- Begun on 22 December 2026. Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- The same bill under a really different number looks new.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do).
- Amounts and addresses are public.
- Reads pain.001 versions 03 to 11.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
