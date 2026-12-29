# Server

Reads the payment file your accounting system already makes, pays it through the company's contract on Stellar testnet, and returns a bank statement. Test money only.

## Look at it first

```
./start.sh demo
```

This makes a new test company and opens one page in your browser. You press one button after another and play the clerk, two approvers, a colleague, a supplier and a customer: from a bank file to a paid supplier, a paid invoice and one statement. Then you try to cheat, and the contract refuses. It needs Python 3.11 or newer and internet, no account and no money. It has no sign-in, so it runs only on your own computer and keeps apart from real data.

"Only watch" plays its nine steps by itself. Where the browser offers a fingerprint, face or screen lock, the supplier's wallet uses it. Otherwise the demo uses a test wallet kept in the page, and says so. `./start.sh practice` is the same demo without a network.

The start looks at the test network first and says what it does. If the contract's code is there, it is used. If the network put it to sleep because nobody used it, it is woken. If it is missing, it is uploaded. It tells the price before it pays. Waking costs about as much as uploading: on 22 December 2026 the price of our code rose from 879 to 3800 test lumens within half a day. A new test account holds 10000. When that is not enough, the server collects from up to ten accounts. If a step needs more than that, or the network does not answer, it stops, says so and names the command for the demo without a network.

## Start

```
./start.sh                              # Stellar testnet, a sign-in for each person
BANKFILE_LEDGER=practice ./start.sh     # the same screens without any ledger, kept apart from the real records
```

Open the address that it prints, http://localhost:4310 (practice: 4330). The pages come from there, and this server answers at the next port. The first start prints five names and passwords, once: `ana` prepares, `ben`, `carla` and `eli` approve, `dora` orders. Two approvers are enough to begin; with the third in, a lost key can be replaced. An approver adds a person, or gives a new password, on the page People. Has every approver lost theirs? `./start.sh server password ben` prints a new one, with the same settings as at the start, such as `BANKFILE_ASSET=both`.

1. Everybody signs in, each in an own browser. `ben` and `carla` press "Approve with my fingerprint", or "Connect my wallet" if they have one. One of them opens the account (about half a minute).
2. `dora` writes an order down: from whom, up to how much, and the contact that she ordered with.
3. `ana` hands in a file. `tests/samples/own-number-and-supplier-number.xml` is one that an accounting system wrote. For CSV and Excel she first says which column is which. What is in order goes to the approvers by itself.
4. A bill for an account that nobody here has paid waits on the page Orders. `dora` says which of her orders it is for, and sends the link that she gets to the contact of the order. The supplier opens it and signs.
5. `ben` and `carla` open Approve and press one button each. One approver alone can release 1000.00 in 24 hours, all approvers counted together; above that two must approve. The last approval pays, in the same transaction.
6. `ana` makes and saves a statement (camt.053), and downloads the status report (pain.002) or the same list with results.

## For a real company: the pages at another place

On one computer this server also hands out the pages. Whoever takes that computer over could then change them. So with a real address the server refuses to start until the pages come from somewhere else:

1. Put the folder `../pages` on a web address of another host. Any host of plain files will do. GitHub Pages is free: in your own copy of this repository press Actions, "Host on GitHub Pages", "Run workflow".
2. Start the server with `BANKFILE_URL=https://bank.example.com` (its own address, behind a proxy that adds HTTPS) and `BANKFILE_PAGES=https://pages.example.org`. It prints the link that people open; the link names the server.

Each person's page makes a key and keeps it. The contract wants that key next to the wallet, so a signature that was made on any other page counts for nothing. Somebody has a new browser? Two approvers agree on the page People.

## Why a line is held

| Reason | Who releases it |
|---|---|
| No invoice number, or text that is not exactly one number or a clean list | preparer types the number, or splits the line; the parts must add up exactly |
| A list such as `G-1 - G-2` in which one invoice was already paid | preparer splits the line and rejects the paid part |
| Invoice already paid | an approver signs for that amount; another approver must approve the batch first |
| Same supplier and amount as another line of the file or a payment of the last 90 days | an approver, with a reason; equal payments such as rent can be marked as expected |
| The number of another payment is in it, of the same supplier or of a similar one with another account or currency | two approvers, each with a reason |
| The number lies inside a paid `INV-1 - INV-3`, which may have meant a range | an approver, with a reason |
| Our records were lost less than 90 days ago, and the supplier is from before that | an approver, after checking that it was not paid |
| Nobody here has paid the account before | who ordered sends the link, and the supplier signs. If nobody wrote the order down before the bill came, pay it at your bank |
| Supplier's fingerprint wallet has no backup, and more than 100.00 would be in it | releases itself when the supplier adds a backup |
| Payment date in the future | releases itself on that day |

One number after ordinary words is accepted: `Rechnung Nr. 408` pays invoice 408. The words are in `bankfile/invoice_words.txt`. Dates, telephone numbers and any other word are held.

A clean list (one separator, every piece a full invoice number) is paid as one line, and every invoice in it counts as paid. Numbers separated only by spaces, shortened lists (`INV-1, 2`), dates and extra words are not clean and are held.

## Salaries

A salary is refused, because everybody could read its amount on the ledger. The company pays it at its bank. The file marks it with the ISO purpose `SALA`, on the payment or on its whole block. Invoices in the same file are paid.

## Customers pay you

1. Print two things on your invoices: the payment reference that your accounting system makes, and the address of the payment page, which the page Statements shows. A payment term is a good place for the address.
2. The customer opens the page, types reference and amount, and gets a code to scan, a link for the wallet, and the same details as text. The page needs no sign-in, and does not say whether an invoice exists.
3. The payment appears under Statements within a minute, and on the next statement as a credit with the payer's address and the reference. The accounting system closes the invoice when it imports that statement.

**Why customers pay a small receiving account and not the contract.** A wallet can write an invoice number (memo) only on a payment to an ordinary account. The network does not allow a memo on a payment to a contract, and a contract has no numbered addresses (M...). So each company has one receiving account. The server moves what arrives there to the contract, at every look (20 seconds), from 1.00 up. Until then the server's own key could move that money; after that only approvers can. Statements count both places as one account.

**Which reference is safe.** A creditor reference (ISO 11649, starts with RF) has check digits, so a typing mistake is noticed: by the page, and again when the money comes in. Only such a reference goes into the statement's field for references. Any other text is passed on as free text, and a person finds the invoice.

| What arrives | What happens |
|---|---|
| Too much, too little, or twice | listed as it is; the accounting system knows the invoice and decides |
| No memo | the account asks for a memo (SEP-29), so wallets that follow that standard refuse to send it. If it comes, it is listed without a reference |
| Another token, also one with the same name | the network refuses it, because the account accepts only the company's token |
| Lumens | arrive, but are not listed and not counted |
| A payment to the contract itself | listed with the payer and without a reference |

**Amounts, payers and references are public on the ledger.**

## Statements

Import each statement **once**. Some accounting systems book the money again when the same statement is imported twice. Every statement has its own id that is never used for other content, and the invoice text in it is returned exactly as it came.

## What protects the money

- The contract, not this server, decides whether a payment is allowed. Approval keys stay in the approvers' browsers.
- A person's page does not trust this server. It works out the batch code from the lines on the screen with the formulas in `../contract/INTERFACE.md`, asks the contract over the public network where each supplier is paid, and refuses to sign if anything differs. The same goes for orders, repeated payments and new people. The code is `../pages/check.js`.
- For that check the company secret is sent to who signs, only after sign-in and only with a request to sign. Suppliers never get it. The browser keeps a hash of it, to notice another company account.
- Two approvers together can replace one (page Approvers). Approvals of a person who left no longer count.
- A payment is written down before it is sent. After a crash the server asks the ledger what was paid.
- Each statement holds only what moved since the last one, opens with the last closing balance, and is refused if the ledger's balance differs. Old statements never change.
- Files with a DOCTYPE, wrong totals or another paying account are refused.

## Network fees

The server's own account pays every network fee, also for suppliers with a fingerprint wallet. Storage prices on the test network jump. On 22 December 2026, one payment of two lines went from 6 to 28 test lumens within three hours, and a new supplier with a fingerprint wallet and a backup from 29 to 65. The first page shows what is left and what the last payment and supplier cost, and warns in plain words when it is not enough for ten more. On the test network the server then gets more free lumens by itself. A call of a supplier that would cost more than 1000 lumens is refused.

## Keep safe

`data/company.json` holds the secret salt. **Back it up. If it is lost, invoices that were paid look new.** `data/server-keys.json` holds the server's own test keys, which pay network fees and issue the test token. If `data/bankfile.db` is lost, uploading the files again brings back which lines were paid, from the ledger. People, typed invoice numbers, releases, old statements and private links are not brought back. The record of which suppliers use a fingerprint wallet is lost too: they can still be paid, but the limit without a backup no longer applies to them, and only those with a backup can spend, on the recovery page.

## Limits

- The contract knows account numbers and addresses as codes, not supplier names. The browser remembers each name it signed for and refuses if the name of an account changes, but the first time it cannot know.
- Approvers and suppliers sign with a fingerprint, face or screen lock, which `../tests/passkey/` runs, or with Varial, which was called Freighter: `../tests/wallet/run.py` runs the real one. Other wallets are not tried. Only the guided demo and practice mode keep a person's own key in the browser.
- Fingerprint wallets need a site with a name and HTTPS, or `localhost`. The limit without a backup is a rule of this server, not of the contract. More limits: `../web/WALLET.md`.
- One company for each start. `BANKFILE_ASSET=both` starts its dollars and its euros together, each at its own address: an invoice that one of them paid waits in the other. People sign in to each, with the same password. For another company, start again with its own `BANKFILE_DATA` and `BANKFILE_PORT`. Behind a site name, start the two one by one; `BANKFILE_BESIDE` names the data folder of the other one. The token is our own test euro, or Circle's test coins with `BANKFILE_ASSET=USDC` or `EURC`: such an account starts empty, and the first page says how to fill it. With only two approvers, a lost wallet cannot be replaced; have three.
- The 90 day check uses this server's records, so it is weaker after they are lost. The check for paid invoice numbers uses the ledger.
- Money received is read from the network's event list, which goes back about a week. A longer stop can make the statement refuse.
- No HTTPS here; a proxy must add it. Passkeys belong to the name of the pages: the server refuses to start under another one while suppliers depend on it, unless `BANKFILE_ACCEPT_NEW_NAME=1`.
- The status report schema is an unofficial copy, see `schemas/README.md`.

## Tests

```
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m pytest tests                       # no network; the approver check needs Node.js, else it is skipped
BANKFILE_TESTNET=1 .venv/bin/python -m pytest tests -k "testnet"
```

Settings: `BANKFILE_ASSET`, `BANKFILE_URL`, `BANKFILE_PAGES`, `BANKFILE_DATA`, `BANKFILE_BESIDE`, `BANKFILE_HOST`, `BANKFILE_PORT`, `BANKFILE_COMPANY`, `BANKFILE_ACCOUNT`, `BANKFILE_LIMIT`, `BANKFILE_NO_BACKUP_LIMIT` (most in a wallet without a backup, 100.00), `BANKFILE_LIMIT_HOURS` (hours over which the limit for one approver is counted, 24), `BANKFILE_CHANGE_WAIT` (seconds before a new supplier address or approver counts, 300), `BANKFILE_WASM`. Company settings count only at the first start. `BANKFILE_OPEN=0` keeps the demo from opening a browser.

Layout: `bankfiles/` turns files into lines and writes the answers; it [works without the rest](bankfiles/README.md). `bankfile/service.py` puts the payment core together and shows what each part needs: `files`, `judging` (why a line is held), `releasing`, `orders` (who ordered from whom), `people`, `batches`, `signing`, `suppliers`, `wallets`, `paying`, `sending`, `receiving`, `books`. `bankfile/ledger/` talks to the contract or the practice ledger; `ledger/opening.py` sets a company up. `bankfile/web.py` is the web server, `bankfile/api/` and `wallet_web.py` hold what it answers, `bankfile/demo/` the guided demo. The pages are in `../pages`, made from `../web`. `testnet.json` names an example company and its transactions; `../README.md` links to them.
