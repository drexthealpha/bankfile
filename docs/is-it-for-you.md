# Is it for you?

It is, if a customer pays you in digital dollars and you owe others for the same job. An agency is the plainest case: its client pays, and the studios and freelancers who did the work are paid in that same payment.

- **The bill is due when your customer pays:** one payment of your customer pays everybody. You give up nothing and wait for nothing.
- **The bill has a later day:** you can lock the money until then. This is what it costs.

## What a lock costs, in days

A bill of 800 is approved today and due on day 60. Your supplier owes 700 of it: 450 to one company, and 250 to that company's own supplier.

| Day | You can use | Locked | Paid |
|---|---|---|---|
| 0 to 19 | the 100 you have | 0 | 0 |
| 20, your customer pays 700 | 100 | 700 | 0 |
| 60, the bill's day | 0 | 0 | 450, 250 and 100 to your supplier |

- **You pay** the same 800, on the same day.
- **You give up** the use of 700 for 40 days.
- **They get** 40 days of knowing that the money is there. Without a lock, they hope.

[One test](../server/tests/test_early.py) runs these days and amounts (`test_the_days_and_amounts_in_is_it_for_you`). Before two approvers say yes, their page shows the most that could be locked, and for how many days.

## Against what you do now

| | Loan | Deposit | [Project bank account](https://www.gov.scot/publications/construction-projects-implementing-project-bank-accounts/) | BankFile |
|---|---|---|---|---|
| Interest | You pay it | None | None to a lender | None |
| Your money leaves | When you repay | Before the goods come | On payment days | On the bill's day |
| Who is sure of the money | Your supplier, once paid | Your supplier | Its subcontractors too | Every company in the chain, from the lock |
| To set up | A lender's yes | Nothing | A bank account for each project | A wallet for each company |
| Worse here | | | | Digital dollars, no outside audit, only the test network so far, a lock cannot be undone |

## What each company does

| Company | To do |
|---|---|
| Below your supplier, without a wallet | Opens a link: 2 presses, 1 field |
| Pays its own supplier with its part | 1 press, 2 fields |
| Has a wallet and only waits for its money | Nothing after it gave its address |

[The browser test](../tests/browser/run.py) counts these presses, and fails when one more is needed.

Three things keep companies out of such chains, says the [Asian Development Bank, page 9](https://www.adb.org/sites/default/files/publication/828506/adb-brief-219-deep-tier-supply-chain-finance.pdf):

- **Buyers have no financing arm.** Here you use your own money.
- **Bringing companies in takes work.** Here it is a link, with nothing to install.
- **Suppliers do not want to show their chain.** Names and invoices are never on the ledger. Amounts and addresses are public.

In China, [12,000 companies](https://www.adb.org/sites/default/files/publication/828506/adb-brief-219-deep-tier-supply-chain-finance.pdf) passed bills on by 2018.

## When to say no

- Your customer does not pay in digital dollars.
- You need that money for wages or anything else before the bill's day.
- A company in the chain takes bank money only, and has no [service that changes it](how-it-works.md#from-coins-to-cash-or-a-bank).
