# BankFile

**Your accounting system already knows how to talk to a bank. BankFile gives it one on Stellar.** It pays the bank payment file your system writes, and answers with the bank statement your system reads. A contract makes sure that no invoice is paid twice, even if our own server turns bad.

## How to run

1. **Setup:** install Python 3.11 or newer and download this repository. No account, no wallet, no real money. Linux; on Windows use WSL.
2. **Environment variables:** none needed, and none is a secret. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:**

```
./start.sh
```

It opens your browser and runs on Stellar testnet. The first supplier is paid after about two minutes. Network down? `./start.sh practice`.

![The guided demo: Steel Ltd is paid after two approvals, and the next file, which asks for paid invoices again, is stopped](docs/demo.png)

## Proven with real accounting systems

We downloaded two widely used open-source ones, checked every file against its published hash, and ran the whole round on testnet: a typed bill ends as "paid", and a customer's payment closes its invoice by itself. [One command each](tests/accounting/README.md) repeats it on your computer.

## What the demo shows

You play five people:

1. Ana, a clerk, uploads a bank file.
2. Steel Ltd, a supplier, gets a wallet with a fingerprint. No app, no fees. Ben confirms.
3. Ben and Carla both approve. Only then is Steel Ltd paid.
4. Next week's file asks for a paid invoice again, spelled differently. It is stopped.
5. A customer pays the company's invoice from an ordinary Stellar wallet.
6. Ana downloads one bank statement for both.

Then you cheat in four ways, as if our server were hacked. The contract refuses.

## Who it is for

Finance teams that pay suppliers or staff abroad, or are paid from abroad and want digital dollars without changing how they work. Their system uses two files that banks agreed on: pain.001, "please pay", and camt.053, "this moved". CSV and Excel work too.

## What is new here

**The contract remembers the invoice, not the file.** A remade file, new numbering, another spelling or two invoices in one payment cannot get an invoice paid again unless a second person agrees. Suppliers' names, bank accounts and invoice numbers never go on the ledger, only codes.

**The approver's browser does not believe the server.** It works out what it signs from the list on the screen, and asks the contract where each supplier is paid.

We searched in December 2026 and found no other Stellar tool that takes a company's bank file and gives a statement back.

## Check it yourself

| Claim | How to check |
|---|---|
| Two invoice lines paid after two approvals | [the payment](https://stellar.expert/explorer/testnet/tx/b679eb90f6b63e9ffbd162ef0a339713abe3834d22ff8026250d8373f74dcec2) |
| The same invoice again: refused | [failed transaction](https://stellar.expert/explorer/testnet/tx/1f29c05ab69ce11aecd4ee4a28258bc203edd6ff4971ba8714e3efbabe5c4af1) |
| Amount changed after approval: refused | [failed transaction](https://stellar.expert/explorer/testnet/tx/06c577e57489c360faecdc6ab723fe81fffc8bbd04938595b37eb5d9b48e51af) |
| Server swaps the supplier's address: refused | [failed transaction](https://stellar.expert/explorer/testnet/tx/51d749de5d58497fd47921a8d59e54f444914639012c0887b6fc0be375257e69) |
| A customer paid with the invoice's reference | [the payment](https://stellar.expert/explorer/testnet/tx/a86c843703fb12b8b9e1d9aa062562511ae69b55150209f1269bfc56c1bfb8b7) |
| These links are real and match this code | `python3 docs/check_claims.py --ledger` |
| 291 server tests, 79 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 77 attacks on the whole system fail | [tests/attack](tests/attack/README.md) |

[This contract](https://stellar.expert/explorer/testnet/contract/CDOM5XJQ5Y3NJ3HUOB5ESGAMM2U2BJWBO25R2YBJCI5J7F2C3O4ZBPIE) made the payment. [It was made](https://stellar.expert/explorer/testnet/tx/c2676b2b69dd0739b19159f5904231c726dd0c4683737e6d146a436e104d6dd4) from `contract/wasm/bankfile.wasm`, SHA-256 `1ef6434d935298654b2a414805d392ad87c93e721bbe705d0d2d7cf37e2cdade`.

Stellar empties testnet a few times a year. Dead links? Your own demo makes new ones.

## Build on it

Two parts work without the rest, each with a tested ten-line example: [read bank files and write statements](server/bankfiles/README.md) in Python, and [the pay-once contract](contract/client/README.md) from your own contract or script.

## Limits

- **Test money only.** No outside security expert has checked this code.
- One approver alone can release up to 1000.00 in 24 hours. You can change this.
- It cannot know if an invoice is real.
- Amounts, payers' addresses and customers' references are public on the ledger.
- One company, one currency. It reads pain.001 versions 03 to 12.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). Other people's work: [list](THIRD-PARTY.md).
