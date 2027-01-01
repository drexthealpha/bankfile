# For developers

| Folder | What it is | Language |
|---|---|---|
| `contract/` | the payment rules, on Stellar | Rust |
| `server/` | reads files, keeps the records, writes statements. It answers with data only | Python |
| `web/` | every page, made with React and shadcn/ui. `pages/` is what `npm run build` makes of it, so nobody needs Node.js to run it | TypeScript |
| `server/bankfiles/` | reads payment files and writes the answers; [works without the rest](../server/bankfiles/README.md) | Python |
| `contract/client/` | the contract for use in [your own contract](../contract/client/README.md) | Rust |
| `contract/relay/` | carries one payment through several contracts. It holds nothing and has no owner | Rust |
| [`online/`](../online/README.md) | the whole demo in one web page, without a server | JavaScript, Python |
| [`tests/attack/`](../tests/attack/README.md) | 90 attacks, crashes and honest payments on the whole system | Python |
| [`tests/accounting/`](../tests/accounting/README.md) | the proof with two real accounting systems, downloaded unedited | Python |
| [`tests/files/`](../tests/files/SOURCES.md) | 20 public payment files with their sources, read by our server and by a second reader | Python |

Read [how-it-works.md](how-it-works.md) first.

Practice mode has the payment rules a second time, in `server/bankfile/ledger/practice.py`. `server/tests/test_same_rules.py` and `contract/src/test/same_rules.rs` do the same 3000 random steps with both, and every answer must be the same. The codes that people sign are made in three places on purpose, because the browser does not trust the server: `server/tests/test_same_codes.py` gives all three the same lists, and the codes must be the same.

## Run the tests

```
./start.sh check                         # every claim of README.md, about 10 minutes: the linked transactions, the tests and the attacks
./start.sh test                          # server, no network, 2 to 4 minutes. Part of it needs Node.js, else it is skipped
cd contract && cargo test                # contract, no network. The first build takes some minutes
cd contract && ./build.sh                # builds the contract file; needs stellar-cli 30.0.1 and: rustup target add wasm32v1-none
python tests/browser/run.py              # the demo and every page in Chromium, in practice mode, about a minute
python tests/browser/minute.py           # the first minute of the hosted page, on testnet: your own team paid through a link, then one press and six companies paid
python tests/wallet/run.py FOLDER        # approvers and a supplier with the real Varial extension, then a thief's page
python tests/people/approvers.py         # three approvers and a supplier with keys in their browsers, on testnet, about 4 minutes
python tests/people/customer.py FOLDER   # a customer signs once with Varial: its invoice and two approved bills are paid, on testnet, about 3 minutes
python tests/people/bank.py              # a paid invoice ends at the supplier's bank (a test service), and a part of the next one too, about 5 minutes
python3 docs/check_claims.py             # does README.md still tell the truth?
```

Those with `tests/people` and `tests/wallet` in their name need the server's packages and Playwright: `server/.venv/bin/pip install playwright && server/.venv/bin/playwright install chromium`, then use `server/.venv/bin/python`. `.github/workflows/network-tests.yml` runs them every Monday and at the press of a button. After a change in `web/`: `cd web && npm ci && npm run build`, then `npm test` (after a first `./start.sh test`), which fetches a browser, plays the demo and opens every page.

With two real accounting systems, on testnet: [tests/accounting](../tests/accounting/README.md). Attacks: [tests/attack](../tests/attack/README.md).

On testnet, after `./start.sh test` has installed what is needed (6 to 8 minutes):

```
cd server && BANKFILE_TESTNET=1 .venv/bin/python -m pytest tests -k testnet
```

`build.sh` with Rust 1.97.0 and stellar-cli 30.0.1 gives exactly the file in `contract/wasm/`. That is how you can tell that the file comes from the source.

## Read a new kind of file

A reader turns one kind of file into a list of payments. It only reports what the file says. Duplicates, suppliers and approvals are handled later, for every reader alike.

1. Make `server/bankfiles/paylist.py`. This one reads a small JSON list:

```python
"""Reads {"id": "...", "payments": [{"iban", "name", "invoice", "amount", "currency"}]}."""
import json

from . import BadFile, Line, PaymentFile


def recognises(data, filename):
    return filename.lower().endswith(".json")


def read(data, filename, currency):
    try:
        content = json.loads(data, parse_float=str, parse_int=str)  # money is never a rounded number
        lines = [Line(row=row, supplier_id=p["iban"], supplier_is_iban=True, name=p["name"], reference=p["invoice"],
                      amount_text=p["amount"], currency=p["currency"])
                 for row, p in enumerate(content["payments"], 1)]
        return PaymentFile("json", content["id"], lines)
    except (ValueError, KeyError, TypeError) as e:
        raise BadFile("This is not a payment list we can read.") from e
```

2. Add its name to `READERS` in `server/bankfiles/__init__.py`, before `"table"`.
3. Add a test beside `server/tests/test_reader.py`, with a real file if its licence allows.

Rules: pass amounts on as text, never as a floating point number. Copy the invoice text exactly. When something is unclear, give the line a `problem` or raise `BadFile`; do not guess. `Line` in `server/bankfiles/__init__.py` explains every field.

## Use the contract from another app

You do not need our server. The short ways are in [contract/client/README.md](../contract/client/README.md): ten lines for your own contract, and ten lines of Python. Any program that can call a Stellar contract can use it. [contract/INTERFACE.md](../contract/INTERFACE.md) has every function, the exact way to make the codes, the errors and the events.

Every company has its own copy of the contract. This asks a contract for its settings and whether an invoice was paid:

```python
import sys
sys.path.insert(0, "contract/testnet")
import bankfile_client as bf
from stellar_sdk import Keypair, scval

CONTRACT = "CDYJALDVKGO7QEF3Y2VKEKMX55VYX4M3AWWDUVBHS7CVLLPR6PTYGMMT"   # the one linked in README.md
net, me = bf.Testnet(), Keypair.random()
net.fund(me)                                   # free test money, only to be allowed to ask

print(net.view(me, CONTRACT, "config", []))
key = bf.payment_key(b"\0" * 32, "My company", "NL91ABNA0417164300", "INV-1")    # use your own 32 secret bytes
print(net.view(me, CONTRACT, "paid", [scval.to_bytes(key)]))
```

Save it as `ask.py` in the main folder and run `server/.venv/bin/python ask.py`. For making a company, linking suppliers, approving and paying, follow `contract/testnet/company.py` and `run_testnet.py`: they do all of it with throwaway keys.

Three things to get right:

- Keep the 32 secret bytes for ever. With others, a paid invoice looks new.
- Split a text that names several invoices, and give one code for each. The contract sees only codes, so it cannot notice.
- Ask the contract what was paid. Do not trust your own records after a crash.
