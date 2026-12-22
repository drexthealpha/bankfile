# BankFile

**Pay suppliers in digital money from the bank payment file your accounting system already makes, with rules that stop the same invoice being paid twice.**

```
./start.sh
```

![Two parts of the demo page: the supplier is paid after two approvals, then a second payment of the same invoice is refused](docs/demo.png)

You need Python 3.11 or newer and internet. No account. Tested on Linux only. A Mac should work; Windows needs its Linux mode (WSL).

**Everything here is a test.** It runs on testnet, the practice copy of the Stellar network. The money is a test token we made up. It is worth nothing.

## What the demo shows

The supplier is paid after two to three minutes. You press buttons and play four people:

1. Ana, a clerk, uploads a bank file.
2. Steel Ltd, a supplier, says where it wants to be paid. Ben confirms.
3. Ben and Carla both approve. Only then is Steel Ltd paid.
4. Next week's file asks for a paid invoice again, spelled differently. It is stopped.
5. Ana downloads a bank statement for the accounting system.

Then you try to cheat in four ways, as if our own server had turned dishonest. A contract refuses. A contract is a small program on the network that holds the money and follows fixed rules.

## Who it is for

Finance teams that pay suppliers abroad and want to do it in digital dollars without changing how they work. Their accounting system makes the bank file it already makes (its name is pain.001), and reads back the bank statement it already reads (camt.053). Nothing in it is changed.

We ran the whole round, invoice to "paid", in two open-source accounting systems without changing any of their files. A supplier needs no wallet beforehand: it opens a link and uses a fingerprint, or gives an address it has.

## What is new here

Reading bank files is not new. An open-source wallet on another network does it, and large companies already sell bank statements for digital money. On Stellar, an open-source tool for paying many people at once takes its own spreadsheet layout.

We searched in December 2026 and found no Stellar tool that takes a company's bank file and gives a statement back. Our twist is what the contract remembers: **the invoice, not the file.** A remade file, new numbering or a joined payment does not get an invoice paid again, unless a second person agrees.

## Check it yourself

| Claim | How to check |
|---|---|
| Two invoice lines were paid after two approvals | [the payment](https://stellar.expert/explorer/testnet/tx/206eb6681cd07862eb403bf99330902b912666465efe0b0a571fd0900fe6663f) |
| The same invoice again: refused | [failed transaction](https://stellar.expert/explorer/testnet/tx/0c679c2aeb34d87550bd20f0be4b6ca3cca5d73b369113ad57926b18601f543f) |
| Amount changed after approval: refused | [failed transaction](https://stellar.expert/explorer/testnet/tx/d25614b4f0df1263cc041619a46279eb6c5473398adbeb3235fb6f91ff5b698e) |
| Server swaps the supplier's address: refused | [failed transaction](https://stellar.expert/explorer/testnet/tx/9e66f51237bd0a4b61a8dc8436cbf67dfbb2a8772b9d7beb79eb7aed12c39808) |
| All the links above are real, and match this code | `python3 docs/check_claims.py --ledger` |
| The server's rules hold | `./start.sh test` |
| 79 contract tests pass | `cd contract && cargo test` (needs Rust) |

<!-- FINAL CONTRACT ID: stands in the next line and in docs/evidence.json. docs/check_claims.py fails when contract/wasm changes. -->
[This contract](https://stellar.expert/explorer/testnet/contract/CCFB4S3PXMSQXRANBWOPCUGBR6HYEFGEDNYZBVKV4OXGHEL4KQUYUE62) made the payment. [It was made](https://stellar.expert/explorer/testnet/tx/2e34e0e108269ced093427e6484d8f241f0e174b2d086e6682122b6bbd7dff2f) from `contract/wasm/bankfile.wasm`, whose fingerprint (SHA-256) is `1ef6434d935298654b2a414805d392ad87c93e721bbe705d0d2d7cf37e2cdade`.

Stellar wipes testnet a few times a year. Dead links? Your own demo run makes new ones. If the network is down, `./start.sh practice` shows the demo without it.

## Limits

- **Not checked by outside security experts. Do not use real money.**
- One approver alone can release up to 1000.00 in 24 hours. More needs two. You can change this.
- It cannot know if an invoice is real, or if someone typed a wrong number.
- One company, one currency. It reads pain.001 versions 03 to 12, CSV and .xlsx. Unclear lines wait for a person.
- Approvers' signing keys are kept in the browser. A supplier can use a [fingerprint wallet](wallet/README.md), tested only with a pretend fingerprint reader, never a phone.
- Fees on testnet change from day to day.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). Other people's work: [list](THIRD-PARTY.md).
