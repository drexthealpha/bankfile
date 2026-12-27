# BankFile

**No supplier invoice gets paid twice by mistake, or paid to a thief.** BankFile pays the bank payment file that your accounting system writes, on Stellar, and answers with the bank statement that your system reads. A contract refuses a second payment and a false account, also when our own server is hacked.

## How to run

1. **Setup:** Python 3.11 or newer, on Linux (on Windows use WSL). No account, no wallet, no real money.
2. **Environment variables:** none needed, none secret. Optional: `BANKFILE_PORT` (4310), `BANKFILE_OPEN=0` (no browser), `BANKFILE_DATA`.
3. **Start:** `./start.sh`

Your browser opens the guided demo on Stellar's test network. The first supplier is paid after about a minute. No network? `./start.sh practice`. Nothing to install at all: [online/](online/README.md) makes a page that runs the whole demo in a browser.

![The end of the demo: Steel Ltd is paid once, and the contract refused four ways to cheat](docs/demo.png)

## Who it is for

Companies that pay suppliers from a list and want to use digital dollars or euros without changing how they work. The clerk hands in the usual file (pain.001, CSV or Excel). Set `BANKFILE_ASSET=USDC` or `EURC` to use Circle's coins; the demo uses a test euro of its own.

## How it stops both

**Paid twice.** The contract remembers every invoice, not the file. A remade file, another spelling or two invoices in one payment cannot get one paid again, unless a second person agrees.

**Paid to a thief.** Nobody here has paid this account before? Then the colleague who ordered says for which order the bill is, and a private link goes to the contact of that order, never to one that came with the bill. Only who has the link can say where to pay. The contract checks that, so an approver who believes a false bill can pay nobody.

**A hacked server.** Approvers sign with the wallet that they have (Varial, once Freighter). The contract also wants the key of the company's page, which comes from another address than the server. A signature from any other page is worth nothing.

## What exists already

| | An invoice twice | A false account |
|---|---|---|
| [Stellar Disbursement Platform](https://developers.stellar.org/docs/platforms/stellar-disbursement-platform/admin-guide/user-interface/payments) | says nothing about it | says nothing about it |
| [Trustpair](https://trustpair.com/?p=2756) | detects duplicates | checks who owns the bank account |
| [Wise](https://wise.com/gb/blog/duplicate-payments) | advises how to look for them | |
| [DalliPay](https://github.com/radynamics/DalliPay) | pays bank files on another ledger | |

Known parts: two approvers, limits, bank files paid on a ledger. New here: a contract that nobody can overrule keeps both promises, for each single invoice.

SPEED-AND-COST

## Check it yourself

| Claim | How to check |
|---|---|
LINKS
| These links are real and match this code | `python3 docs/check_claims.py --ledger` |
| N server tests, 85 contract tests | `./start.sh test`, and `cd contract && cargo test` |
| 82 attacks on the whole system fail in practice mode, P of them also on the test network | [tests/attack](tests/attack/README.md) |
| Two real accounting systems close their invoices | [tests/accounting](tests/accounting/README.md) |

CONTRACTLINE

Stellar empties its test network a few times a year. Dead links? Your own demo makes new ones.

## Build on it

Each part works without the rest: [bank files and statements](server/bankfiles/README.md) in Python, and [the pay-once contract](contract/client/README.md) from your own contract or script. Its test uses it for scholarships.

## Limits

- **Test money only.** No outside security expert has checked this code.
- One approver alone can release up to 1000.00 in 24 hours. You can change this.
- An order written down only after the bill came needs a second colleague who gives the same contact. If both copy it from the thief, he is paid.
- It cannot know whether an invoice is fair.
- Amounts and addresses are public on the ledger, for salaries too.
- The fingerprint wallet was tested with a test device, not with a real finger.
- One company, one currency. It reads pain.001 versions 03 to 12.

## More

[How it works](docs/how-it-works.md) · [For developers](docs/for-developers.md) · [Server](server/README.md) · [Contract](contract/INTERFACE.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

Licence: [Apache-2.0](LICENSE). Other people's work: [list](THIRD-PARTY.md).
