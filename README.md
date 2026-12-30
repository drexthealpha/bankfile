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

**An approved bill is money, and it goes on down the chain.** With a bill of 40 a supplier paid [25 to one company](https://stellar.expert/explorer/testnet/tx/8eb5548bd8f43bd856f8527b1ffdd2d8fa7bba13350093d1a47f2b48fbc5dcf5) and [10 to another](https://stellar.expert/explorer/testnet/tx/297643c31afe02b726efc99ab712fd5e1b6345a188f5a8d5f85f4060d10d4f24). The first paid [15 to a third](https://stellar.expert/explorer/testnet/tx/c23fd08d869b7a896ebd407a797e07b4419bf82da7726991d0206f5985c7a98f) with its part. [16, where 15 was left](https://stellar.expert/explorer/testnet/tx/85d21fab336eb72f6dd0d0803a494a9fdf0f6ac53f57ead174b28fa6e200d6b2), was refused. The third was paid [alone](https://stellar.expert/explorer/testnet/tx/630a1c45a05323a333d3a23364b8ca31f103f8f4f45f7cb37888440b56a69fe2), then the company [paid the rest](https://stellar.expert/explorer/testnet/tx/d26092bef7545bbe6fc2dd211c0bb4c21dc866789f655ca5365cd3df141e9d54). [Your contract can take bills too](contract/client/README.md).

In China [Yunxin and Digipo](https://forklog.com/en/borrowed-creditworthiness/) pay on with a buyer's bill too. There it is a claim on the buyer. **Here the money is locked in a contract**, up to a limit that two approvers set, and the company [cannot take it out](https://stellar.expert/explorer/testnet/tx/8d1822f89f54a3bc4f698ee15acdee8d626eca4343ff965f91baa6d7bd7e01b4). Parts count in full, and nobody lends.

**Why lock it?** A supplier that cannot buy material stops your order. The cost: you cannot use that money before the bill's day.

On Stellar, a supplier can sell its bill for 2% less in [Mai Shago Pay](https://github.com/Sireadell/Mai-shago-pay), and investors pay it early in [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState). [Airswift](https://github.com/airswiftio/scf) splits it, but sets nothing aside before the buyer pays in. [Mandate](https://github.com/Chima30/mandate) limits who is paid and how much.

**A signature given on a thief's page pays nothing.** An approval needs the approver's wallet and the key of the company's own page. [Signed on another page](https://stellar.expert/explorer/testnet/tx/62c624385379ccac113acc155d54544e50b52027524ea5b5c1e88db13ea39b37): refused.

## Who it is for

**Importers and exporters that pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) in stablecoins in 2025, at home and abroad.

[A valve maker in Pune](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid 5.6 million rupees to a thief after a false email with new bank details. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the usual file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/4033951a38a39b041f431e521367b1b2e89e6a73a400bfb3adee3ceeb3689a28) cost 0.018 test lumens.
- **Approvers and suppliers** need no app: a key in the browser is enough ([paid](https://stellar.expert/explorer/testnet/tx/9e9d1d1b796e8949a41b2a502ada3144b2ba97fd37e9cfd523b4e90e9e1ed135), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/979bc0181703b3adc8583b9569c1ad37357b00d83fa48a186d9e88d8b4de4861)).
- **The supplier** can be paid sooner: it [offers to take less](https://stellar.expert/explorer/testnet/tx/4fd14a86fdd29765cf1eca992a2f8a51ce46407b18af234ffdfb5f903a2b688f), an approver [pays](https://stellar.expert/explorer/testnet/tx/e4a9d4e480551d288ac1a99328329e50fbed01aabba5e1ac67ad06184c4b110a), and the company keeps the rest.

## How it stops both

The contract remembers every invoice. Only a private link, sent to the contact of an older order, says where a new account is paid.

- [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) says nothing about repeated invoices, and [asks for a code sent by phone and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready).
- [Invoisio](https://github.com/Kaylahray/Invoisio) records an invoice once, after it was paid elsewhere.
- [Smart Treasury](https://smarttreasury.io/docs) keeps the number as a private note, and pays only addresses on the company's list.

## Check it

| Claim | See it |
|---|---|
| It paid three invoices with 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/4033951a38a39b041f431e521367b1b2e89e6a73a400bfb3adee3ceeb3689a28) by [the contract](https://stellar.expert/explorer/testnet/contract/CDENFZTEZN7XIR3YITYKX47ZFF3BTWW3UZEKITN7YBUAXTPALHA36BIE), [made here](https://stellar.expert/explorer/testnet/tx/d1b37360a2bb484efbdbd2eb092eb91d2d71e488b5cbb5e5e069f45002439dab) |
| A customer paid an invoice's address | [the payment](https://stellar.expert/explorer/testnet/tx/c50e59b2ae496ac3d9bbb8910cd8db29c2842f7146d2db08cd39270c1386cd0c) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/72766fb23bb1e44c627d12cfe78bdc455af58df57f07c31d38be5bb8fc95828e), [amount changed](https://stellar.expert/explorer/testnet/tx/6cbade9c9f01deb611f9aece4bdaf711a7dd5f63a63d2e89a8c35c27f03310d9), [a thief let in](https://stellar.expert/explorer/testnet/tx/e933b3c947c9905db8561f69bd8f3acf54f7d3b74e51721ebbde3435468c4e83) |
| Two approvers took the company's own money out | [60.00](https://stellar.expert/explorer/testnet/tx/8abf4c5db29b12244a06cabbee75cf0f4d67b872efdd52f6e6fdd7724e2e72b2) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/c99c17f8e191fa7f16fdae595e2d2a664fbbf48722430447c5bbbe4863b278db) |
| It paid bills from two real accounting systems | [Tryton](https://stellar.expert/explorer/testnet/tx/31ea837f7ed98b5d2429cec41bb8659438c4b0d7bb8dd7f3c489295d302971d4), [Odoo](https://stellar.expert/explorer/testnet/tx/0043bd78db69f26fea00460d47bc908a5f2c94d16ba67457b7ee3cc88464eb6e) ([how](tests/accounting/README.md)) |
| 387 server tests, plus 9 on the test network, and 113 contract tests | `./start.sh test`, `cd contract && cargo test` |
| 90 attacks on the whole system fail | [what they try](tests/attack/README.md) |

[More runs](docs/for-developers.md#run-the-tests): a wallet extension, a payout to a bank.

Contract code: `90ea27a929a57c23f55feea70861175765fdc6f61ee4268e7a5042044fea1b93`.

## Limits

- Begun on 22 December 2026. Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- The same bill under a really different number looks new.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do), the next one here.
- Amounts and addresses are public.
- Reads pain.001 versions 03 to 11.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Bank files in Python](server/bankfiles/README.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
