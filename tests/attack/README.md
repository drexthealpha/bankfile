# Attacks on the whole system

94 attacks, crashes and honest payments, driven over HTTP the way people use it. Most try to make the server and the contract pay wrongly. The others are honest payments that must go through. They were written from the payment rules, before the code was read.

```
python3 run.py self-check        # checks the tests themselves, some seconds, no server
python3 run.py practice          # the server on its practice ledger, about 10 minutes
python3 run.py testnet B P T C   # the real contract, about 1 hour for these four groups
```

`practice` and `testnet` need the server's packages: run `./start.sh test` in the main folder once, then use `../../server/.venv/bin/python`. Add letters or codes to run only some cases.

| Group | What it tries | Cases |
|---|---|---|
| F | files: repeated, remade, respelled, wrong, hostile | 32 |
| P | people: missing, repeated, altered, expired and cancelled approvals, changed addresses | 14 |
| C | crashes: killed, records lost, network lost | 8 |
| M | several invoices in one text | 12 |
| R | possible repeats with another reference | 7 |
| S | bank statements | 4 |
| B | approved bills used before their day: twice, by a stranger, with parts that are more than the bill, paid on by who has no part, set aside by one approver alone, paid early without an offer, for an offer from a cancelled approval, or used on after a cancel | 12 |
| T | thieves: a false bill, a changed account, a page of the thief, and people who do not look | 5 |
| K | questions about the rules themselves, listed apart | 13 |

A case passes only if the ledger shows exactly the payments that the rules allow, and in most cases a fresh good invoice must still be paid afterwards, so that a dead server cannot pass by paying nothing. On testnet the ledger is asked, never the server.

`self-check` runs every case against an honest model in memory, and then against 59 deliberately broken copies of it. Each broken copy must be caught.

## Results, 31 December 2026

| | Passed |
|---|---|
| Practice ledger, all eight scored groups | 94 of 94 |
| Stellar testnet, groups B, P, T and C | 39 of 39 |
| Questions (K), practice ledger | 13 of 13 |
