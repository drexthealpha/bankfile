# BankFile

[![Contract](https://github.com/drexthealpha/bankfile/actions/workflows/contract.yml/badge.svg)](https://github.com/drexthealpha/bankfile/actions/workflows/contract.yml) [![Server and pages](https://github.com/drexthealpha/bankfile/actions/workflows/server.yml/badge.svg)](https://github.com/drexthealpha/bankfile/actions/workflows/server.yml)

**Your customer pays once. Everybody below you is paid in the same second. Only you need BankFile.**

**The problem.** Your customer pays you. Your supplier still waits, and its own suppliers wait for it. US subcontractors say they wait [51 days on average](https://billd.com/blog/billds-sixth-annual-national-subcontractor-market-report-reveals-the-playbook-behind-the-industrys-fastest-growing-subcontractors/).

**What BankFile does.** You approve what you owe. Your supplier pays its suppliers with parts of it. Your customer signs one payment: you keep your share, and everybody below you gets theirs. Nobody lends. If one contract refuses, your customer keeps its money and can pay you alone.

**What is new.** On the [payment page](server/README.md#customers-pay-you) a customer [signed once with Varial](https://stellar.expert/explorer/testnet/tx/c8bd2b0d65576eb66c33647c608f9e8b518de92e4970e207abed16e731781c0e), paying its invoice and two approved bills. [Another payment](https://stellar.expert/explorer/testnet/tx/cf07c2c748bd992a8a1656be447524f1afe6735e41a95171477a9c1371e6593e) paid a chain of five companies that have only a wallet. Also [through three companies](https://stellar.expert/explorer/testnet/tx/ca722f8e9b77a985648b51641507d11f2572190dda2cabc672dec69069813399) with [own contracts](contract/client/README.md#through-several-companies-in-one-transaction) ([by the server](https://stellar.expert/explorer/testnet/tx/26be17496d6bb6239e1b1251a015d79eb3d8e897b4ec00db1ba9886d7919c4ec), [first run](https://stellar.expert/explorer/testnet/tx/5576fcaa0e3d038d58b20f569afb671f50f109138f5a1a3b67684b76169f20ff)). [Airswift](https://github.com/airswiftio/scf) splits bills on Stellar, but each company collects its part after the buyer pays. No [compared project](docs/how-it-works.md#similar-projects) does this.

**[Try it in under a minute](https://drexthealpha.github.io/bankfile/)**: type your team, get a link, and your client pays everybody in one payment. [Video](docs/demo.mp4).

![Mine Co sees that 300.00 is set aside for it](docs/chain.png)

A hacked server cannot pay an invoice twice without a second person ([limits](SECURITY.md#known-weak-points)).

## How to run

1. **Setup:** Python 3.11 or newer, on Linux or macOS 15 (Windows: WSL).
2. **Environment variables:** none. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

Offline: `./start.sh practice`.

**Check it:** `python3 docs/check_claims.py --ledger`. Everything: `./start.sh check`, 10 minutes.

## When the bill has a later day: the lock

1. You [approve](https://stellar.expert/explorer/testnet/tx/8ae279c71ebebde87c327f1df3e4869fb30953bb794380a05089934fa7d0b73e) a bill of 800, holding 270.
2. Your supplier pays its own suppliers [500](https://stellar.expert/explorer/testnet/tx/615953849993f1582594f0999cc1612a11711ff871bb92cfe6c861c0dc9fac03) and [200](https://stellar.expert/explorer/testnet/tx/bb72d47d1fd4606bc3383002a6bbcfa7848098a697fcd9c5e067af36a3d7b193) with it, and the first [pays a third](https://stellar.expert/explorer/testnet/tx/a1844a880817509f7e59df29ccd8bb2c0b38303492e8c22616f46065522f1857). All wait.
3. [Your customer pays](https://stellar.expert/explorer/testnet/tx/3a3c787e4b108220d42b5a339e6343c2c5f00f0ddbb091f032b044d111b6d4ca). [One call](https://stellar.expert/explorer/testnet/tx/808bf999ebe35dde1872a77125c15d767f27d11017e75ac197d3c59c782508bd) locks 700 for the three. You [cannot take it out](https://stellar.expert/explorer/testnet/tx/1312d6ec7993b61f861c4f2d04305b26937e6585c49e8aff9055582fd9dc50ce).
4. On its day, [one payment](https://stellar.expert/explorer/testnet/tx/02c0ebcae40595948bc6ba7c8407051b61cfaaf415bf71f4b9d9b2e6d2e4b819) pays all four.

**[Each customer invoice](https://stellar.expert/explorer/testnet/tx/cf4213f308640b36978371c53430614f45319bfff65ed8d62694c429eccf8c05) has its own address on one contract**, new in Protocol 30. [The server has no key](server/README.md) to that money.

## Who it is for

**First: agencies that pay freelancers from what their client pays, in digital dollars.** One contract is enough, and a freelancer only opens a link. Companies pay each other [about $226 billion a year](https://www.mckinsey.com/industries/financial-services/our-insights/stablecoins-in-payments-what-the-raw-transaction-numbers-miss) in stablecoins.

On US government construction contracts, subcontractors must be paid within 7 days of the contractor, [at every level](https://www.acquisition.gov/far/52.232-27).

[Is it for you?](docs/is-it-for-you.md) The last company opens a link: 2 presses, 1 field. All of them must accept digital dollars ([send to your bank](docs/how-it-works.md#from-coins-to-cash-or-a-bank)).

- **The clerk** uploads the file (pain.001 versions 03 to 11, CSV, Excel) and pays in digital dollars or euros (`BANKFILE_ASSET=USDC ./start.sh server`, or `EURC`). [Three invoices](https://stellar.expert/explorer/testnet/tx/170197ea352958e16482b623b639310ae1290bdc3b574957797da83ba0ad3a35) cost 0.019 test lumens.
- **Approvers and every company in the chain** need [only a browser](docs/how-it-works.md#people-without-a-wallet) ([paid](https://stellar.expert/explorer/testnet/tx/7dd0a1b370213dba0566709b37eafa3554ac80496dd43aa591482e010ba3c142), [paid after one was lost](https://stellar.expert/explorer/testnet/tx/82c69704d65a601ad0795a12a81bd87c73580bbd2d2fda8e18d17d6e25a5d2e4)).

## What a hacked server cannot do

![Six cheats, each refused](docs/demo.png)

## Check it

| Claim | See it |
|---|---|
| Three invoices paid | [the payment](https://stellar.expert/explorer/testnet/tx/170197ea352958e16482b623b639310ae1290bdc3b574957797da83ba0ad3a35) by [the contract](https://stellar.expert/explorer/testnet/contract/CDYJALDVKGO7QEF3Y2VKEKMX55VYX4M3AWWDUVBHS7CVLLPR6PTYGMMT), [made here](https://stellar.expert/explorer/testnet/tx/5930cdd7e4fc33d9e0a93b412827c42fbc803ea034448cc25a418e48bfa4b728) |
| The contract refused each trick | [paid again](https://stellar.expert/explorer/testnet/tx/c473fc622da7fc876bdf21288ec683924654ff94dc30d36a2d13584fcc62cae8), [amount changed](https://stellar.expert/explorer/testnet/tx/86d672380219d3c02b3634b8defe81a408938aba8e90c76ee8ae2e591a36c5cb), [signed on a thief's page](https://stellar.expert/explorer/testnet/tx/86211515b273c91efb59666f2c79a5402d01b96e078a0695daaf7d43789d2c7e), [a thief let in](https://stellar.expert/explorer/testnet/tx/53761e6066ee6766b5b21924eed4a83664fd504e4c40e8f634bdec90d871b97a) |
| No cent of a bill is used twice | Of 40: a supplier [25](https://stellar.expert/explorer/testnet/tx/7953d7a10e60b03fc1dc329f323aa52312abcba8b72298ada94bf3fce2003f3e) and [10](https://stellar.expert/explorer/testnet/tx/8c19db2ead7924902f84f5f97728d2aa8382dc6a79845f46cf647e9a01c8e956), the first company [15](https://stellar.expert/explorer/testnet/tx/e67d1c97b72a7a3390dfbf04bc9920d1fd73022287d24407ec89761cafb68a07); [16](https://stellar.expert/explorer/testnet/tx/58e7de513f4f1e0d8cd229f71ad6752b252215f4f3a91d97d7acce0077afb2af) was refused. Paid [alone](https://stellar.expert/explorer/testnet/tx/73b41a4b4033f8afb0040fd43eb25b9a8da2670308f3ecec803d87d4e8479260), then [the rest](https://stellar.expert/explorer/testnet/tx/49d92ae6681f491e9e1d1a2ff22ac916b7a145b583c069cb0014f061015c7f1e) |
| A cancel before the lock ends it for good | [part](https://stellar.expert/explorer/testnet/tx/0cb6139136d70079429e8f3caddc54c8e74b2b820195374200bf2c375d8ae19c) |
| Two approvers took money out | [60.00](https://stellar.expert/explorer/testnet/tx/06ff054beb1f3b1df2a51375ed3a92546d8b04e7d413d89fdea8a16964665b2f) ([how](docs/how-it-works.md#taking-your-own-money-out)) |
| It pays Circle's test USDC | [a payment](https://stellar.expert/explorer/testnet/tx/3ef6fe278a6c322ad17511e76c1260b5958f7a0b7fa7d6890cf42712aa0437ea) |
| Two accounting systems | [Tryton](https://stellar.expert/explorer/testnet/tx/e06be0b477014867454ff2c5f52e39ca0e467eed3fd455de60f7b38bcfbd0389), [Odoo](https://stellar.expert/explorer/testnet/tx/44e75d1664a5c5515ee392623d280ac809ef1763ccc1e99a9b51201480f962e1) ([how](tests/accounting/README.md)) |
| 417 server tests, [13 on testnet](https://github.com/drexthealpha/bankfile/actions/runs/53157795181), 123 contract tests | `./start.sh test`, `cd contract && cargo test` |
| 312 wrong changes to the payment code, each caught by a test | [Run](https://github.com/drexthealpha/bankfile/actions/runs/53138098335) |
| 90 attacks, crashes and honest payments end right | [each one](tests/attack/README.md) |

Contract code: `da832a32d345d4f58f41cd740481b899aa53dbdd1e2a7bf4e1a550e204ea6fc4`.

## Real and simulated

- **Real:** the contract, the signatures and every linked transaction, on Stellar's test network.
- **One payment:** on the payment page and first page, not in the twelve steps.
- **Simulated:** the companies, played by the page, the server or you, and the demo's dollars, our test token. The bank that pays out is Stellar's test service. `practice` runs the contract's rules in Python.

## Limits

- Begun 22 December 2026. No outside audit. [The way to real money](docs/real-money.md).
- Only the server, not the contract, spots a bill under another number (same supplier and amount, 90 days).
- One approver alone: up to 1000.00 in 24 hours.
- A new supplier's first bill with no older order is [paid at your bank](docs/how-it-works.md#what-it-cannot-do).
- Amounts and addresses are public.

## More

[How it works](docs/how-it-works.md), [For developers](docs/for-developers.md), [Server](server/README.md), [Contract](contract/INTERFACE.md), [Bank files in Python](server/bankfiles/README.md), [Security](SECURITY.md)

Licence: [Apache-2.0](LICENSE). [Other people's work](THIRD-PARTY.md).
