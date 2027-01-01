# How it works

Three parts: the company's accounting system, our server, and a contract on the Stellar test network. The server prepares. The contract decides.

A **contract** here is a small program stored on the network. It holds the company's test money and moves it only when its rules are met. Nobody, including us, can skip them.

```mermaid
flowchart LR
    A[Accounting system] -- "1. bank file (pain.001)" --> S[BankFile server]
    D[Dora, who ordered] -- "2. private link" --> P[Supplier]
    P -- "3. signs: pay me here" --> S
    B[Ben, approver] -- "4. signs the list" --> S
    C[Carla, approver] -- "5. signs the same list" --> S
    S -- "lines and signatures" --> K{{Contract}}
    K -- "6. pays, or refuses" --> P
    C2[Customer] -- "7. pays an invoice" --> K
    K -- "8. what moved" --> S
    S -- "9. bank statement (camt.053)" --> A
```

`pain.001` and `camt.053` are the names of two file formats that banks agreed on: one says "please pay these", the other says "this is what moved".

## The payment rules

The contract enforces these, even against our own server:

1. **An invoice is paid once.** Each invoice gets a code made from the company, the supplier and the invoice number. Capital letters, spaces, signs and words such as "invoice" before it do not matter: `INV-2026/0417`, `inv 2026/0417` and `2026/0417` give the same code. The file's name, the order of lines and the amount are not in the code, so a remade file changes nothing. A supplier has one code for all its bank accounts. The server keeps that list of accounts, see below.
2. **Paying an invoice again needs a second person**, who signs for that invoice and that amount.
3. **No invoice number, no payment.** One payment for several invoices marks each of them as paid.
4. **Approvals are for an exact list.** If an amount, supplier, address or invoice changes afterwards, that line is refused.
5. **Small sums need one approver, larger ones two.** Everything approved by one person alone counts together over a time window: 1000.00 in 24 hours unless you set another limit. Splitting a big payment into small ones does not help.
6. **Money goes only where the supplier said**, and only the holder of the link that a colleague sent can say it. A new address of a supplier who has one waits (5 minutes in this test version), and an approver or the old address can stop it. Who sent the link cannot pay that supplier alone, so nobody can let an own wallet in and pay it.
7. **Everybody signs twice at once:** with the wallet, and with a key that the company's page keeps. So what is signed on any other page counts for nothing.
8. **A bill with a later date is approved early and paid on that day**, or from the hour that the bank file names (DtTm). The approvers sign that moment too. Until then the supplier's page has one button for it, **Pay my own supplier with this bill:** the supplier says whom it owes and how much, and that part of the bill counts at full value. It can do so again with what is left, and never for more than the bill. Whoever gets a part can pay its own supplier with it in the same way, and so on down the chain. No part is smaller than one twentieth of the bill, so nobody can block a bill with many tiny parts. **The company decides how much**, because it has a reason and a cost. The reason: a supplier that cannot buy material stops your order, and in a [survey of 2019](https://www.thebci.org/static/e5803f73-e3d5-4d78-9efb2f983f25a64d/BCISupplyChainResilienceReportOctober2019SingleLow1.pdf) 24.9% of companies said that disruptions began mainly at a supplier's supplier, and 12.2% even further down. The cost: you cannot use that money before the bill's day. Nothing can be set aside before two approvers sign how much may be, for each supplier apart. So one supplier never uses up what you keep for another. One of them can lower it. Before they sign, the page shows which approved bills could be locked, how much, and for how many days. **You do not need the money yet:** when the account does not hold enough, the parts of the bill wait. As soon as a customer has paid enough, the server asks the contract to lock the money for all of them at once, so one payment covers the whole chain. Anybody else may ask it too. Until then nothing is promised, and whoever has such a part sees that on its page. From the lock on nothing else can be paid with that money. Whoever gets a part sees on a page of its own that the money is set aside, and for which day. From that day on each part is paid, also alone, when there is no money for the rest of the bill. That stays so when the approval ends, an approver leaves or the supplier moves. **A cancel stops the bill:** parts that wait end for good, the supplier gets nothing and can give nobody a new part, and only the parts that are locked already are paid on their day. Approved again, the bill pays what those parts left. If the company pauses its payments, a part comes 7 days after its day at the latest. A wallet that stops accepting the money holds up its own part and nobody else's. Until it is paid, everybody still owes its own supplier. Nobody lends, and nobody takes a share ([how that is kept fair](#without-interest)). Another contract can take a bill too: [the example](../contract/client/README.md).
9. **People can be stopped.** An approval ends after its date and can be cancelled, also for a bill that the supplier used already. One approver can pause all payments, two must agree to resume. A pause holds back what is set aside for others for 7 days at most. Two approvers together can replace a third.
10. **Names, bank account numbers and invoice texts never go on the ledger**, only codes that need the company's secret to make. Amounts and Stellar addresses are public. A wallet that a supplier makes on our page is new, so its address names nobody. A supplier that uses its own known wallet shows who it is.

## When the next company has a contract too

A company in the chain can keep its money in a contract of its own, with its own approvers. A third contract, the relay, carries the money through both in one transaction, and anybody may start it on the bill's day:

```mermaid
flowchart LR
    X[Anybody] -- "starts it on the bill's day" --> R{{Relay, holds nothing}}
    Y{{Your contract}} -- "the part that it locked" --> O{{Ore Ltd's contract}}
    O -- "the bill that Ore's approvers approved" --> M[Mine Co]
    R -.-> Y
    R -.-> O
```

In Ore Ltd's own BankFile this is one button: on the page of the file with its approved bill, it pastes the link to its part of your bill. At most 8 of its bills can go along, they may not be due later than yours, and both companies must use the same coin, such as USDC.

If one of the two contracts refuses, nothing moves in either. [The code, the test and its limits](../contract/client/README.md#through-several-companies-in-one-transaction).

## What the server does before that

It reads the file, refuses it if the totals do not add up, and **holds** every line it is not sure about, with a reason. A person then decides. Examples: no clear invoice number, an account that nobody here has paid before, the same supplier and amount within 90 days. The full list is in [server/README.md](../server/README.md#why-a-line-is-held).

What is in order goes to the approvers by itself. Before an approver signs, the page works out the code of the list and asks the contract where each supplier is paid. If the server shows one list and asks for a signature on another, the page refuses.

## An account that nobody here has paid before

It may be a new supplier, a changed account, a lost one, or a thief. All go the same way:

1. Whoever orders from a supplier for the first time adds the order: from whom, up to how much, and the e-mail address or telephone number that they ordered with. With the supplier's bank account in the order, the link of step 3 is made at once, and the first bill needs no second step.
2. A bill asks for money to an unknown account. The colleague who ordered says for which of the own orders it is. Only a colleague with an order sees the bill.
3. The page makes a link with a secret code, for the contact of the order. The contract learns the other half of the code.
4. The supplier opens the link, chooses a wallet and signs. The contract accepts only an address that is signed with the code.

An order that was added after the bill came, or after another unpaid bill with nearly the same name, may be the thief's own story, also when several colleagues repeat it. It opens no account. The server checks this rule. So does the colleague's own page: it remembers when it first showed each account and each order. When a hacked server hides that the account came first, the page still asks the colleague to confirm that you paid an earlier bill of this supplier at your bank. The contract demands the rest: a colleague signs, and only the holder of the link says where to pay. The bill stays on hold, and an honest one is paid at the bank as before.

**From the second bill on, that supplier is paid here.** An approver says on the bill that you paid it at your bank. The colleague then adds the order, before the next bill comes, and the link goes out as usual. A thief gets no further: his first bill was not paid, so every order after it stays too late. The bill that your bank paid is not paid here again.

**Suppliers you have already** come in with one press: on the page Orders, choose the supplier list or the open orders that your accounting system exports (CSV). With bank accounts in the list, every link is made at once, as a table for the mail merge of your mail program. Without them, one press makes the links when the bills come. A list needs no amounts.

**One supplier with two accounts.** When the contact of the order is paid already under a name that is alike, no link is made. The new account joins that supplier, so its paid invoices stay paid, and the money goes where the supplier said before. When the contact differs, the same invoice number is held if the name is alike or the amounts differ by a tenth or less. The reason names the earlier payment, and an approver decides.

**Which bill was that?** Each payment carries a number: the start of the bill's code, which means nothing to others. The supplier's private link lists its paid bills with their numbers, so the money in the wallet can be matched to the bill.

## Money that comes in

A customer opens the payment page, types the reference and the amount from the invoice, and gets an address that belongs to this invoice alone. The reference is inside the address, so there is no memo to forget. The money goes straight into the contract, and the server has no key that could move it. The next statement lists it with its reference, and the accounting system closes the invoice. A reference with check digits (RF...) is checked twice for typing mistakes.

**With a wallet in the browser the customer signs once.** That pays its invoice, and in the same transaction the approved bills that are due. Your records then name the customer's own transaction for each of them. If a contract refuses a bill, the invoice is paid alone, and the bills after it.

What customers pay in can go straight out to suppliers: it is the same account. A company can also add money from its bank: [Circle](https://www.circle.com/circle-mint) changes it into USDC or EURC for companies it has checked.

## Without interest

- A bill is paid in full, on its day. Nobody can buy it for less in BankFile. The contract has two functions for a lower price that a supplier offers itself, `offer` and `pay_early`. No page and no address of this program calls them.
- A part of a bill that pays somebody counts for its full amount: 300.00 of the bill pays a debt of 300.00.
- This says how BankFile works. It is not a religious ruling.

## People without a wallet

Nobody has to install anything. A supplier opens its private link, presses **Make a wallet with a key** and keeps the key that the page shows. An approver presses **Approve with this browser**, and the key stays in that browser. Whoever can use that browser can approve as that person. The company pays the network fees. Somebody who has a Stellar wallet uses that instead.

**A company further down the chain** gets a link from who pays it. The supplier presses **My supplier has no wallet** and sends the link. The new company makes its wallet there in the same way, and its address comes back into the supplier's form by itself. The server only hands it on: the address is signed with a code that is in the link alone, and the supplier's page checks that. The same link then shows the money that is there for that company, and with it the company can pay its own suppliers. A link makes one wallet, works for 30 days, and a bill can have 20.

**A lost key:** two other approvers let the approver in with a new one, and the old one counts no more. A supplier that lost its key asks its contact at the company for a new link. The next bills go to the new wallet; the money in the old one is lost, like cash.

Before an approver signs, the page compares what it is about to sign with the list on the screen. It also asks the contract whether the number was paid in another spelling, such as RG-2026/417 for INV-2026/0417, and warns, even if the server says nothing. It guesses the usual words, years, zeros and a `-2` behind, not every one: a bill paid as `X-2026-0417` and sent again as `INV-2026-0417` would pass if the server is hacked and both approvers miss it.

## From coins to cash or a bank

A supplier that made its wallet on our page and was paid in USDC presses **Send to my bank**. It types its bank account on the page of a service that takes the coins and pays bank money, sees what arrives and what the service keeps, and says yes. The company never sees the bank details. The money can also go to any address on Stellar. A company further down the chain has the same button on its own page, once its part is paid.

The service here is Stellar's own test service, [testanchor.stellar.org](https://testanchor.stellar.org/.well-known/stellar.toml). It moves no real money and takes 1 to 10 at a time. The page speaks Stellar's standards for this (SEP-1, SEP-10, SEP-24), so a real service that speaks them can take its place in `server/bankfile/ledger/testnet.py`; none was tried. A supplier with an own Stellar wallet uses the services of that wallet, such as [cash at MoneyGram](https://stellar.org/usdc). `python tests/people/bank.py` plays it all: a paid invoice ends at the bank, and so does a part of the next one.

## Taking your own money out

Your company is let in like any supplier. A colleague adds an order from your own company, with its bank account and your treasurer's address. The treasurer opens the link and signs with the company's wallet. Then a payment to that account goes into a bank file with a number such as `OUT-1`, and two approvers release it. So one person alone cannot empty the account.

On the test network [a company took all it had left](https://stellar.expert/explorer/testnet/tx/06ff054beb1f3b1df2a51375ed3a92546d8b04e7d413d89fdea8a16964665b2f), after the contract had refused one approver alone. To play it again: [`contract/client/tests/pass_on_testnet.py`](../contract/client/tests/pass_on_testnet.py).

## Salaries

A salary is refused, because everybody could read its amount on the ledger. The company pays it at its bank. The file marks it with the ISO purpose `SALA`, on the payment or on its whole block. Invoices in the same file are paid.

## If something breaks

The server writes a payment down before sending it. After a crash it asks the contract what was really paid, and does not trust its own notes. If its database is lost, uploading the old files again brings back which lines were paid.

One file must never be lost: `server/data/company.json`. It holds the company's secret. With another secret, paid invoices look new.

## What it cannot do

- It cannot tell whether an invoice is honest, or whether a clerk typed the wrong number. The same invoice under a really different number looks new.
- It cannot pay a new supplier when nobody added the order before the bill came. A thief's bill looks exactly like that. So that nobody has to remember it, bring in your whole supplier list as a file, as often as you like. A bill that still comes first is paid at your bank. The next one can be [paid here](#an-account-that-nobody-here-has-paid-before).
- A colleague who sends the link to a thief lets him in. See [SECURITY.md](../SECURITY.md).
- It gives a statement, and not every accounting system can read one. Two that can, unchanged, are tested in [tests/accounting](../tests/accounting/README.md).

The exact functions, codes and errors are in [contract/INTERFACE.md](../contract/INTERFACE.md).

## Real cases it holds

[A Pune valve maker](https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/) paid a thief 5.6 million rupees after a false email and got it back. [Richmond](https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf) paid 50 invoices twice, $5.76 million, and recovered most. [BankFile holds these bills](../server/tests/test_real_cases.py).

## Similar projects

Who else pays the companies below a supplier, read on 31 December 2026:

| | A bill is split down the chain | The buyer's money is locked before the bill's day | One payment goes through several companies' own contracts |
|---|---|---|---|
| BankFile | Yes, [`assign_waiting` and `pass_on`](../contract/INTERFACE.md) | Yes, [`lock`](../contract/INTERFACE.md), as soon as a customer pays | Yes, [`pay_all`](../contract/client/README.md#through-several-companies-in-one-transaction) |
| [Airswift](https://github.com/airswiftio/scf), on Stellar | Yes, [`split`](https://github.com/airswiftio/scf/blob/b3258128eab48c0892cbf53ce2153ded317f1230/soroban/scf_soroban/src/contract.rs#L153) | No. The buyer sends the money in [`pay_off`](https://github.com/airswiftio/scf/blob/b3258128eab48c0892cbf53ce2153ded317f1230/soroban/scf_soroban/src/contract.rs#L294), and each owner takes its part in [`redeem`](https://github.com/airswiftio/scf/blob/b3258128eab48c0892cbf53ce2153ded317f1230/soroban/scf_soroban/src/contract.rs#L220) | No, one contract for all |
| [Project bank accounts](https://www.gov.scot/publications/construction-projects-implementing-project-bank-accounts/), at a bank | No bill is split. Each subcontractor is paid from the account | Kept apart from the contractor's money, in one bank account for each building project | No contracts |
| [Ringfence](https://github.com/Milliebanned/ringfence), on another chain | A certificate is split down to the second tier | No. It pays out when the client pays, and holds back only the retention | No, one contract for each project |

With `collect` that one payment is the customer's own, so nobody waits between the two.

Others refuse a repeated invoice: [Doppel](https://github.com/Timosdev99/doppel-stellar) and [Cubiczan OrbitPay](https://github.com/Cubiczan/cubiczan-orbitpay-stellar) in a contract, [Invoisio](https://github.com/Kaylahray/Invoisio) after a payment elsewhere. Bills sell for less in [Mai Shago Pay](https://github.com/Sireadell/Mai-shago-pay), [Payper](https://github.com/cansarihan/payper), [LiquiFact](https://github.com/Liquifact) and [StellarSettle](https://github.com/StellarState). [Mandate](https://github.com/Chima30/mandate) limits payees and amounts. [LedgerHold](https://github.com/FFW-gus/ledgerhold) pays no one further down.
