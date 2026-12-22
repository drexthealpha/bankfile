# Server

Reads the payment file your accounting system already makes, pays it through the company's contract on Stellar testnet, and returns a bank statement. Test money only.

## Start

```
./start.sh                              # Stellar testnet; needs Python 3.11 or newer and internet
BANKFILE_LEDGER=practice ./start.sh     # the same screens without any ledger
```

Open http://127.0.0.1:4310. The first start prints three names and passwords, once: `ana` prepares, `ben` and `carla` approve. Lost one? `./start.sh password ben` prints a new one.

1. `ben` and `carla` sign in, each in their own browser window, and make an approval key. One of them opens the account (about a minute).
2. `ana` uploads a file. `tests/samples/dolibarr.xml` is a real one. For CSV and Excel she first confirms which column is which.
3. `ben` makes a private link for a supplier. Open it in another window, make the demo wallet, sign. `ben` confirms.
4. `ana` releases or rejects held lines and sends the batch for approval. `ben` approves; above 1000.00 `carla` approves too. The server then pays.
5. `ana` makes a statement (camt.053) and downloads the status report (pain.002) or the same list with results.

## Why a line is held

| Reason | Who releases it |
|---|---|
| No invoice number, or text that is not exactly one number or a clean list | preparer types the number, or splits the line; the parts must add up exactly |
| A list such as `G-1 - G-2` in which one invoice was already paid | preparer splits the line and rejects the paid part |
| Invoice already paid | an approver signs for that amount; another approver must approve the batch first |
| Same supplier and amount as a payment of the last 90 days, or a shared number | an approver, with a reason; equal payments such as rent can be marked as expected |
| Supplier has no linked address | supplier signs, approver confirms |
| Payment date in the future | releases itself on that day |

A clean list (one separator, every piece a full invoice number) is paid as one line, and every invoice in it counts as paid. Numbers separated only by spaces, shortened lists (`INV-1, 2`), dates and extra words are not clean and are held.

## Statements

Import each statement **once**. Some accounting systems book the money again when the same statement is imported twice; Odoo 19 did in our test. Every statement has its own id that is never used for other content, and the invoice text in it is returned exactly as it came.

## What protects the money

- The contract, not this server, decides whether a payment is allowed. Approval keys stay in the approvers' browsers.
- A payment is written down before it is sent. After a crash the server asks the ledger what was paid.
- Each statement holds only what moved since the last one, opens with the last closing balance, and is refused if the ledger's balance differs. Old statements never change.
- Files with a DOCTYPE, wrong totals or another paying account are refused.

## Keep safe

`data/company.json` holds the secret salt. **Back it up. If it is lost, invoices that were paid look new.** `data/server-keys.json` holds the server's own test keys, which pay network fees and issue the test token. If `data/bankfile.db` is lost, uploading the files again brings back which lines were paid, from the ledger. People, typed invoice numbers, releases and old statements are not brought back.

## Limits

- An approver sees the total, the count and a batch code in the signing window, but trusts this server for the list behind that code.
- The wallets are demo keys in the browser. Other wallets are not connected. A contract wallet (C...) can sign outside and paste the signed request.
- One company, one currency (EUR), one token. The approvers cannot be replaced after opening.
- The 90 day check uses this server's records, so it is weaker after they are lost. The check for paid invoice numbers uses the ledger.
- Money received is read from the network's event list, which goes back about a week. A longer stop can make the statement refuse.
- No HTTPS here. Behind a proxy that adds it, set `BANKFILE_HTTPS=1`.
- The status report schema is an unofficial copy, see `schemas/README.md`.

## Tests

```
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m pytest tests                       # no network
BANKFILE_TESTNET=1 .venv/bin/python -m pytest tests -k "testnet"
```

Settings: `BANKFILE_DATA`, `BANKFILE_HOST`, `BANKFILE_PORT`, `BANKFILE_COMPANY`, `BANKFILE_ACCOUNT`, `BANKFILE_LIMIT`, `BANKFILE_CHANGE_WAIT` (seconds before a new supplier address counts, 300), `BANKFILE_WASM`. Company settings count only at the first start.

Layout: `readers/` turns files into lines; `bankfile/service.py` holds the payment rules; `bankfile/ledger/` talks to the contract or the practice ledger; `bankfile/statement.py` writes the answers; `bankfile/web.py` is the screens. `bankfile/static/stellar-sdk-17.5.0.min.js` is Stellar's own library, unchanged (Apache 2.0).
