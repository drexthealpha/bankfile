# Server

Reads the payment file your accounting system already makes, pays it through the company's contract on Stellar testnet, and returns a bank statement. Test money only.

## Look at it first

```
./start.sh demo
```

This makes a new test company and opens one page in your browser. You press one button after another and play the clerk, two approvers, a supplier and a customer: from a bank file to a paid supplier, a paid invoice and one statement. Then you try to cheat, and the contract refuses. It needs Python 3.11 or newer and internet, no account and no money. It has no sign-in, so it runs only on your own computer and keeps apart from real data.

Where the browser offers a fingerprint, face or screen lock, the supplier's wallet uses it. Otherwise the demo uses a test wallet kept in the page, and says so. `./start.sh practice` is the same demo without a network.

The start looks at the test network first and says what it does. If the contract's code is there, it is used. If the network put it to sleep because nobody used it, it is woken. If it is missing, it is uploaded. It tells the price before it pays. Waking costs about as much as uploading: on 22 December 2026 the price of our code rose from 879 to 3800 test lumens within half a day. A new test account holds 10000. When that is not enough, the server collects from up to ten accounts. If a step needs more than that, or the network does not answer, it stops, says so and names the command for the demo without a network.

## Start

```
./start.sh                              # Stellar testnet, a sign-in for each person
BANKFILE_LEDGER=practice ./start.sh     # the same screens without any ledger
```

Open http://127.0.0.1:4310. The first start prints three names and passwords, once: `ana` prepares, `ben` and `carla` approve. Lost one? `./start.sh password ben` prints a new one.

1. `ben` and `carla` sign in, each in their own browser, and connect their Stellar wallet. One of them opens the account (about a minute).
2. `ana` uploads a file. `tests/samples/own-number-and-supplier-number.xml` is one that an accounting system wrote. For CSV and Excel she first confirms which column is which.
3. `ben` makes a private link for a supplier. Open it in another window. The supplier chooses "Use my fingerprint or face (no app needed)" or "I already have a Stellar wallet", and signs. `ben` confirms.
4. `ana` releases or rejects held lines and sends the batch for approval. `carla` approves, because who linked a supplier cannot pay it alone. One approver alone can release 1000.00 in 24 hours, all approvers counted together; above that both must approve. The server then pays.
5. `ana` makes a statement (camt.053) and downloads the status report (pain.002) or the same list with results.

## Why a line is held

| Reason | Who releases it |
|---|---|
| No invoice number, or text that is not exactly one number or a clean list | preparer types the number, or splits the line; the parts must add up exactly |
| A list such as `G-1 - G-2` in which one invoice was already paid | preparer splits the line and rejects the paid part |
| Invoice already paid | an approver signs for that amount; another approver must approve the batch first |
| Same supplier and amount as another line of the file or a payment of the last 90 days, or a shared number | an approver, with a reason; equal payments such as rent can be marked as expected |
| The number lies inside a paid `INV-1 - INV-3`, which may have meant a range | an approver, with a reason |
| Our records were lost less than 90 days ago, and the supplier is from before that | an approver, after checking that it was not paid |
| Supplier has no linked address | supplier signs, approver confirms |
| Supplier's fingerprint wallet has no backup, and more than 100.00 would be in it | releases itself when the supplier adds a backup |
| Payment date in the future | releases itself on that day |

One number after ordinary words is accepted: `Rechnung Nr. 408` pays invoice 408. The words are in `bankfile/invoice_words.txt`. Dates, telephone numbers and any other word are held.

A clean list (one separator, every piece a full invoice number) is paid as one line, and every invoice in it counts as paid. Numbers separated only by spaces, shortened lists (`INV-1, 2`), dates and extra words are not clean and are held.

## Salaries

When the file marks a payment as a salary (ISO purpose `SALA`, on the payment or on its whole block), the text of the line, such as `Gehalt September 2026`, takes the place of the invoice number. Nobody types anything, and the same person is paid once for each text. A second text for the same amount in the same month, or less than 20 days later, is held as a possible repeat. The approver sees every line. The statement books the salaries of one batch as one sum with their count and without names, as banks do. On the ledger every amount and address stays public.

## Customers pay you

1. Print two things on your invoices: the payment reference that your accounting system makes, and the address of the page `/pay`. A payment term is a good place for the address.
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

**Amounts, payers and references are public on the ledger, for salaries and invoices alike.**

## Statements

Import each statement **once**. Some accounting systems book the money again when the same statement is imported twice. Every statement has its own id that is never used for other content, and the invoice text in it is returned exactly as it came.

## What protects the money

- The contract, not this server, decides whether a payment is allowed. Approval keys stay in the approvers' browsers.
- An approver's browser does not trust this server for the list. It works out the batch code from the lines on the screen with the formulas in `../contract/INTERFACE.md`, asks the contract over the public network where each supplier is paid, and refuses to sign if anything differs. The same goes for supplier links, repeated payments and new approvers. The code is `bankfile/static/check.js`.
- For that check the company secret is sent to approvers, only after sign-in and only with a request to sign. Suppliers and clerks never get it. The browser keeps a hash of it, to notice another company account.
- Two approvers together can replace one (page Approvers). Approvals of a person who left no longer count.
- A payment is written down before it is sent. After a crash the server asks the ledger what was paid.
- Each statement holds only what moved since the last one, opens with the last closing balance, and is refused if the ledger's balance differs. Old statements never change.
- Files with a DOCTYPE, wrong totals or another paying account are refused.

## Network fees

The server's own account pays every network fee, also for suppliers with a fingerprint wallet. Storage prices on the test network jump. On 22 December 2026, one payment of two lines went from 6 to 28 test lumens within three hours, and a new supplier with a fingerprint wallet and a backup from 29 to 65. The first page shows what is left and what the last payment and supplier cost, and warns in plain words when it is not enough for ten more. On the test network the server then gets more free lumens by itself. A call of a supplier that would cost more than 1000 lumens is refused.

## Keep safe

`data/company.json` holds the secret salt. **Back it up. If it is lost, invoices that were paid look new.** `data/server-keys.json` holds the server's own test keys, which pay network fees and issue the test token. If `data/bankfile.db` is lost, uploading the files again brings back which lines were paid, from the ledger. People, typed invoice numbers, releases, old statements and private links are not brought back. The record of which suppliers use a fingerprint wallet is lost too: they can still be paid, but the limit without a backup no longer applies to them, and only those with a backup can spend, on the recovery page.

## Limits

- The page that checks the list also comes from this server. The check stops a wrong list, a changed database or a manipulated answer. It does not stop someone who replaces the page itself; for that the page would have to come from another place, such as a browser extension.
- The contract knows account numbers and addresses as codes, not supplier names. The browser remembers each name it signed for and refuses if the name of an account changes, but the first time it cannot know.
- Approvers sign with Varial, which was called Freighter: `tests/wallet/run.py` runs the real one. Other wallets are not tried. Only the guided demo and practice mode keep keys in the browser. A supplier's own wallet must be a contract wallet (C...), which signs outside and pastes the signed request.
- Fingerprint wallets need a site with a name and HTTPS, or `localhost`. The limit without a backup is a rule of this server, not of the contract. More limits: `../wallet/README.md`.
- One company, one currency (EUR), one token. With only two approvers, a lost key cannot be replaced; have three. Give a new person a sign-in with `./start.sh person NAME approver`.
- The 90 day check uses this server's records, so it is weaker after they are lost. The check for paid invoice numbers uses the ledger.
- The payment page is on this server. To let customers reach it, publish `/pay` and `/static` through your web server, and nothing else.
- Money received is read from the network's event list, which goes back about a week. A longer stop can make the statement refuse.
- No HTTPS here. Behind a proxy that adds it, set `BANKFILE_HTTPS=1` and `BANKFILE_URL=https://your.name`. Passkeys belong to that name: the server refuses to start under another one while suppliers depend on it, unless `BANKFILE_ACCEPT_NEW_NAME=1`.
- The status report schema is an unofficial copy, see `schemas/README.md`.

## Tests

```
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m pytest tests                       # no network; the approver check needs Node.js, else it is skipped
BANKFILE_TESTNET=1 .venv/bin/python -m pytest tests -k "testnet"
```

Settings: `BANKFILE_DATA`, `BANKFILE_HOST`, `BANKFILE_PORT`, `BANKFILE_COMPANY`, `BANKFILE_ACCOUNT`, `BANKFILE_LIMIT`, `BANKFILE_NO_BACKUP_LIMIT` (most in a wallet without a backup, 100.00), `BANKFILE_LIMIT_HOURS` (hours over which the limit for one approver is counted, 24), `BANKFILE_CHANGE_WAIT` (seconds before a new supplier address or approver counts, 300), `BANKFILE_WASM`. Company settings count only at the first start. `BANKFILE_OPEN=0` keeps the demo from opening a browser.

Layout: `bankfiles/` turns files into lines and writes the answers; it [works without the rest](bankfiles/README.md). `bankfile/service.py` puts the payment core together: `files`, `judging` (why a line is held), `releasing`, `batches`, `signing`, `suppliers`, `wallets`, `paying`, `books`. `bankfile/ledger/` talks to the contract or the practice ledger; `ledger/opening.py` sets a company up. `bankfile/web.py` is the web server, `bankfile/screens/` and `wallet_web.py` hold its pages, `bankfile/demo/` the guided demo. The supplier's wallet pages come from `../wallet/built`. `testnet.json` names an example company and its transactions; `../README.md` links to them. `bankfile/static/stellar-sdk-17.5.0.min.js` is Stellar's own library, unchanged (Apache 2.0).
