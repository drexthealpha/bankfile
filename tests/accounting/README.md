# The proof with two real accounting systems

Each command downloads one accounting system as its makers published it, checks the hashes, and runs it against our server and contract on Stellar testnet. Nothing in it is changed, before or after. Only test money moves, and everything stays in `.work/` here.

| Command | System | Needs besides Python and internet | Time |
|---|---|---|---|
| `./tryton.sh` | Tryton 8.2 | nothing | about 10 minutes the first time |
| `./odoo.sh` | Odoo Community 19.0 with the free bank file add-ons of the Odoo Community Association | git, Python 3.12 or 3.13, the PostgreSQL server programs, 1.5 GB of disk | about 15 minutes the first time |

`./odoo.sh download` does only the download and the hashes.

These are the only places in this repository that name accounting systems, because a script must name what it downloads. Both names belong to their owners, who have nothing to do with this project.

## What you should see

Every line `PASS`, a link for each payment, and at the end the state of each invoice as the accounting system tells it:

```
Our server: upload, who ordered sends two suppliers their link, two people approve
        Steel Ltd   paid  https://stellar.expert/explorer/testnet/tx/94341a18...
        Bolt SA     paid  https://stellar.expert/explorer/testnet/tx/94341a18...
        Unknown BV  held  
  PASS  two suppliers are paid, the unknown one waits
  PASS  the same file again is refused

Odoo: an invoice to a customer. The customer pays it from an ordinary Stellar wallet
        Mill GmbH   480.00 with reference INV/2026/00001  https://stellar.expert/explorer/testnet/tx/456554b1...

Our server makes the bank statement, and Odoo imports it with its own importer
  PASS  the statement fits the bank standard

What Odoo says now
        Steel Ltd   paid             0.00 left to pay
        Bolt SA     paid             0.00 left to pay
        Unknown BV  not_paid       999.00 left to pay
        Mill GmbH   paid             0.00 left to pay
  PASS  both paid bills are closed
  PASS  the customer's invoice is closed
  PASS  the bill that was not paid is still open
```

## What happens in it

1. A person types three supplier bills. The accounting system writes its normal bank file.
2. Our server reads that file. Two suppliers get the link of who ordered, say where to be paid, and are paid after two approvals. The third has not, so it waits. The same file again is refused.
3. The accounting system makes an invoice for a customer, with its own payment reference. The customer pays from an ordinary wallet, through the link on our payment page.
4. Our server makes one bank statement. The accounting system imports it with its own importer and closes both bills and the customer's invoice. Nobody picks an invoice.

The steps are in `loop.py`. `tryton_books.py` and `odoo_books.py` press the same buttons as a person, through each system's own interface. The company is set up by the same scripts, because a new accounting system knows no bank account and no supplier.

## How the hashes are checked

| | |
|---|---|
| Python packages, both systems | pip compares each download with the hash that PyPI publishes, listed in `tryton.txt`, `odoo.txt` and `odoo_addons.txt`, and refuses any other file |
| Installed files | `installed_files.py` compares every file with the hash list inside its package, before and after the run |
| Odoo's source | fetched by commit id, which is a hash over every file. Afterwards git confirms that no file was changed or added |

## Good to know

Import each statement once: both systems book the money again when a person imports the same statement twice. Every statement of ours has its own number, so a person can tell.
