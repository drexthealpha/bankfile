# BankFile

**Approve one bill, and it pays a whole chain.** Your supplier pays its own suppliers with parts of the approved bill, and they pay theirs. Your next customer's payment covers them all.

BankFile pays your accounting system's bank file on Stellar and gives back a bank statement. Within [one currency account](SECURITY.md#known-weak-points), an invoice number is paid twice only if a second person agrees, and only at the address that the supplier signed for, even when our server is hacked.

![Six ways to cheat, each refused: no money moved](docs/demo.png)

## How to run

1. **Setup:** Python 3.11 or newer, on Linux or macOS 15 (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

The guided demo opens on Stellar's test network: press **Only watch**. Offline: `./start.sh practice`. [Without install](online/README.md).

**Check every claim:** `./start.sh check`, 10 minutes.

## What is new

**A bill waits for your customer's money, then locks it for the whole chain.** An importer held 270. With a bill of 800, its supplier paid [500](https://stellar.expert/explorer/testnet/tx/106cddc44a16befd259afbbb70fd8207b35b66fd3fef24c34f789242e1e2bca8) and [200](https://stellar.expert/explorer/testnet/tx/b3182a1d1da6c96bab0df4d27b59ef45062d404d57c5d60b74b18a1ff12d73c8), and the first company [paid a third](https://stellar.expert/explorer/testnet/tx/89e3e1994f35c2ade9d09d3a54e27a027fcccfcb723d34da6aa2d30e434fcf53). All waited. [One customer paid](https://stellar.expert/explorer/testnet/tx/cf4213f308640b36978371c53430614f45319bfff65ed8d62694c429eccf8c05), and [one call](https://stellar.expert/explorer/testnet/tx/df7170707396be18436c8d26986ee7ab8eb9aace57d766309c5706b31054bcdb) locked 700 for the three. On a small bill's day, [one payment](https://stellar.expert/explorer/testnet/tx/c47467b5cbe3109ef9db209413ba618d4329c5e3c14ba9136086a55ce1bbc3ac) gave all three their part. A cancel before that ends it all for good, [part](https://stellar.expert/explorer/testnet/tx/0cb6139136d70079429e8f3caddc54c8e74b2b820195374200bf2c375d8ae19c) and [offer](https://stellar.expert/explorer/testnet/tx/4756a861421d34135dba46804d7c00e77e511458f83babfaf116cbf19c5cb0cb).

**No cent is used twice.** With a bill of 40 a supplier paid [25](https://stellar.expert/explorer/testnet/tx/7953d7a10e60b03fc1dc329f323aa52312abcba8b72298ada94bf3fce2003f3e) and [10](https://stellar.expert/explorer/testnet/tx/8c19db2ead7924902f84f5f97728d2aa8382dc6a79845f46cf647e9a01c8e956). The first company paid on [15](https://stellar.expert/explorer/testnet/tx/e67d1c97b72a7a3390dfbf04bc9920d1fd73022287d24407ec89761cafb68a07). [16, where 15 was left](https://stellar.expert/explorer/testnet/tx/58e7de513f4f1e0d8cd229f71ad6752b252215f4f3a91d97d7acce0077afb2af), was refused. One part was paid [alone](https://stellar.expert/explorer/testnet/tx/73b41a4b4033f8afb0040fd43eb25b9a8da2670308f3ecec803d87d4e8479260), then [the rest](https://stellar.expert/explorer/testnet/tx/49d92ae6681f491e9e1d1a2ff22ac916b7a145b583c069cb0014f061015c7f1e). [Your contract can take bills too](contract/client/README.md).

In China [Yunxin and Digipo](https://forklog.com/en/borrowed-creditworthiness/) pass on a claim on the buyer. **Here the money is locked in a contract**, up to a limit that two approvers set for each supplier, and the company [cannot take it out](https://stellar.expert/explorer/testnet/tx/f7f3c2a78b17b7077ec55d0254be95522a7b63e93a8944c49eae1f4e3312cf22). Nobody lends.

**Why lock it?** A supplier that cannot buy material stops your order: in a [2019 survey](https://www.thebci.org/static/e5803f73-e3d5-4d78-9efb2f983f25a64d/BCISupplyChainResilienceReportOctober2019SingleLow1.pdf), 24.9% of companies had disruptions that began at a supplier's supplier. The cost: you cannot use locked money before the bill's day.

Refusing a repeated invoice is not new: [Doppel](https://github.com/Timosdev99/doppel-stellar) and [Cubiczan OrbitPay](https://github.com/Cubiczan/cubiczan-orbitpay-stellar) do it in a contract too, and [Invoisio](https://github.com/Kaylahray/Invoisio) after a payment elsewhere. A supplier can sell its bill for less in [Mai Shago Pay](https://github.com/Sireadell/Mai-shago-pay), [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState). [Airswift](https://github.com/airswiftio/scf) splits it, but holds no money for it before the buyer pays in. [Mandate](https://github.com/Chima30/mandate) limits who is paid and how much. [LedgerHold](https://github.com/FFW-gus/ledgerhold) pays no one further down.

**A signature given on a thief's page pays nothing.** It needs the key of the company's own page too. [Signed on another page](https://stellar.expert/explorer/testnet/tx/86211515b273c91efb59666f2c79a5402d01b96e078a0695daaf7d43789d2c7e): refused.

## Who it is for

**Importers and exporters that pay suppliers abroad in digital dollars.** Companies paid each other [an estimated $226 billion](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) in stablecoins in 2025. The IMF: ["a tool for paying overseas suppliers"](https://www.imf.org/en/news/articles/2026/06/16/stablecoins-in-nigeria).

[A valve maker in Pune](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid a thief 5.6 million rupees after a false email, and got it back. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and recovered most. [BankFile holds these bills](server/tests/test_real_cases.py).

- **The clerk** uploads the file (pain.001, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC` or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/170197ea352958e16482b623b639310ae1290bdc3b574957797da83ba0ad3a35) cost 0.019 test lumens.
- **Approvers and every company in the chain** need [only a browser](docs/how-it-works.md#people-without-a-wallet) ([paid](https://stellar.expert/explorer/testnet/tx/7dd0a1b370213dba0566709b37eafa3554ac80496dd43aa591482e010ba3c142), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/82c69704d65a601ad0795a12a81bd87c73580bbd2d2fda8e18d17d6e25a5d2e4)).
- **The supplier** can be paid sooner: it [offers less](https://stellar.expert/explorer/testnet/tx/75c1123549f59e223c8d5079483d08314c98f16baac54f10e43af9a9ee330fd4) and an approver [pays](https://stellar.expert/explorer/testnet/tx/12c121697c43852bcf5223f988a131e69e562efd56e7a68d3f170c37466fd07d).

## How it stops both

The contract remembers every invoice. Only a private link, sent to an older order's contact, says where a new account is paid.

[Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/overview) [asks for a phone code and a birth date](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/making-your-wallet-sdp-ready).

## Check it

| Claim | See it |
|---|---|
| Three invoices paid, 1730.00 | [the payment](https://stellar.expert/explorer/testnet/tx/170197ea352958e16482b623b639310ae1290bdc3b574957797da83ba0ad3a35) by [the contract](https://stellar.expert/explorer/testnet/contract/CDYJALDVKGO7QEF3Y2VKEKMX55VYX4M3AWWDUVBHS7CVLLPR6PTYGMMT), [made here](https://stellar.expert/explorer/testnet/tx/5930cdd7e4fc33d9e0a93b412827c42fbc803ea034448cc25a418e48bfa4b728) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/c473fc622da7fc876bdf21288ec683924654ff94dc30d36a2d13584fcc62cae8), [amount changed](https://stellar.expert/explorer/testnet/tx/86d672380219d3c02b3634b8defe81a408938aba8e90c76ee8ae2e591a36c5cb), [a thief let in](https://stellar.expert/explorer/testnet/tx/53761e6066ee6766b5b21924eed4a83664fd504e4c40e8f634bdec90d871b97a) |
| Two approvers took the company's money out | [60.00](https://stellar.expert/explorer/testnet/tx/06ff054beb1f3b1df2a51375ed3a92546d8b04e7d413d89fdea8a16964665b2f) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/3ef6fe278a6c322ad17511e76c1260b5958f7a0b7fa7d6890cf42712aa0437ea) |
| It paid bills from two accounting systems | [Tryton](https://stellar.expert/explorer/testnet/tx/e06be0b477014867454ff2c5f52e39ca0e467eed3fd455de60f7b38bcfbd0389), [Odoo](https://stellar.expert/explorer/testnet/tx/44e75d1664a5c5515ee392623d280ac809ef1763ccc1e99a9b51201480f962e1) ([how](tests/accounting/README.md)) |
| 398 server tests, plus 9 on the test network, and 120 contract tests | `./start.sh test`, `cd contract && cargo test` |
| 94 attacks on the whole system fail | [what they try](tests/attack/README.md) |

Contract code: `da832a32d345d4f58f41cd740481b899aa53dbdd1e2a7bf4e1a550e204ea6fc4`.

## Limits

- Begun on 22 December 2026. Runs on Stellar's test network. No outside audit. [The way to real money](docs/real-money.md).
- A bill under another number looks new.
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do).
- Amounts and addresses are public.
- Reads pain.001 versions 03 to 11.

## More

[How it works](docs/how-it-works.md), [For developers](docs/for-developers.md), [Server](server/README.md), [Contract](contract/INTERFACE.md), [Bank files in Python](server/bankfiles/README.md), [Security](SECURITY.md), [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
