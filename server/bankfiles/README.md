# bankfiles

Reads the payment file an accounting system writes for its bank, and writes the answers that system reads back. It does not pay anyone and does not know any ledger: you do the paying, however you like. It needs Python 3.11 and `lxml`, nothing else.

```
pip install ./server/bankfiles
```

It is not on a package index yet.

## Ten lines

```python
from pathlib import Path
from bankfiles import read, statement

file = read(Path("payments.xml").read_bytes())
moves = []
for line in file.lines:
    print(line.name, line.supplier_id, line.reference, line.amount_text, line.currency)
    moves.append(statement.payment(file, line, tx="the id of your payment", at="2026-12-22T10:00:00Z"))
total = sum(move["cents"] for move in moves)
xml = statement.bank_statement(1, "DE89370400440532013000", "EUR", opening=500_000, closing=500_000 - total,
                               moves=moves, made_at="2026-12-22T18:00:00Z", network="my ledger", company="my company")
Path("statement.xml").write_bytes(xml)
```

`opening` and `closing` are whole cents. Ask your ledger for `closing`, do not work it out as this example does: a difference then raises `NotBalanced` instead of making a wrong statement.

## What it reads and writes

| | |
|---|---|
| Reads | pain.001 versions 03 to 12, the German 002.03 and 003.03, the Swiss 03.ch.02; CSV and .xlsx once a person has confirmed the columns (`table.look`, `table.confirm`) |
| Writes | camt.053.001.02 (`statement.bank_statement`), pain.002.001.03 (`statement.status_report`), and a CSV or .xlsx with Status, Date and Receipt columns added (`table_writer.write`) |

Every entry carries the transaction code `STELLAR`. Salaries (a file can mark them) are booked as one total, so the books do not show who earns what. Every answer is checked against the ISO 20022 schema before you get it.

## What you must handle

* **`BadFile`**: the whole file is refused. `reason` is plain words for a person, `code` an ISO 20022 reason code for the status report. Wrong totals, a wrong number of payments, a DOCTYPE and more than 5 MB are refused.
* **`line.problem`**: this one line cannot be paid; it is `(code, reason)`.
* **`line.many_invoices`**: the line pays several invoices. Do not treat its reference as one.
* **`line.reference` can be empty, and `supplier_id` is text from the file.** Check an IBAN with `values.iban_ok(line.supplier_id)`.
* **Amounts are text.** `values.to_cents("730.50")` gives 73050, or `None` when the text is not an amount in whole cents.
* **Money that arrives**: `statement.deposit(cents, tx, at, payer, memo)`. The memo is what the payer wrote; a sound creditor reference (RF...) in it goes into the field meant for it.
* **It keeps no memory.** The same file read twice gives the same lines twice. Preventing a second payment is your job; [the contract](../../contract/client/README.md) can do it for you.

## Licence

Our code: Apache-2.0. The files in `schemas/` are copies of ISO 20022 definitions from unofficial sources and keep their owners' rights; see `schemas/README.md`.
