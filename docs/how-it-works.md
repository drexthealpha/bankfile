# How it works

Three parts: the company's accounting system, our server, and a contract on the Stellar test network. The server prepares. The contract decides.

A **contract** here is a small program stored on the network. It holds the company's test money and moves it only when its rules are met. Nobody, including us, can skip them.

```mermaid
flowchart LR
    A[Accounting system] -- "1. bank file (pain.001)" --> S[BankFile server]
    P[Supplier] -- "2. signs: pay me here" --> S
    B[Ben, approver] -- "3. signs the list" --> S
    C[Carla, approver] -- "4. signs the same list" --> S
    S -- "5. lines and signatures" --> K{{Contract}}
    K -- "6. pays, or refuses" --> P
    C2[Customer] -- "7. pays an invoice" --> K
    K -- "8. what moved" --> S
    S -- "9. bank statement (camt.053)" --> A
```

`pain.001` and `camt.053` are the names of two file formats that banks agreed on: one says "please pay these", the other says "this is what moved".

## The payment rules

The contract enforces these, even against our own server:

1. **An invoice is paid once.** Each invoice gets a code made from the company, the supplier and the invoice number. Capital letters, spaces and signs do not matter: `INV-2026/0417` and `inv 2026 0417` give the same code. The file's name, the order of lines and the amount are not in the code, so a remade file changes nothing.
2. **Paying an invoice again needs a second person**, who signs for that invoice and that amount.
3. **No invoice number, no payment.** One payment for several invoices marks each of them as paid.
4. **Approvals are for an exact list.** If an amount, supplier, address or invoice changes afterwards, that line is refused.
5. **Small sums need one approver, larger ones two.** Everything approved by one person alone counts together over a time window: 1000.00 in 24 hours unless you set another limit. Splitting a big payment into small ones does not help.
6. **Money goes only to an address the supplier signed for** and an approver confirmed. Changing it needs the supplier's old address or two approvers, and then a wait (5 minutes in this test version). The approver who confirmed a supplier cannot pay that supplier alone, so nobody can add their own wallet and pay it.
7. **People can be stopped.** An approval ends after its date and can be cancelled. One approver can pause all payments, two must agree to resume. Two approvers together can replace a third.
8. **Names, bank account numbers and invoice texts never go on the ledger**, only codes that need the company's secret to make. Amounts and Stellar addresses are public.

## What the server does before that

It reads the file, refuses it if the totals do not add up, and **holds** every line it is not sure about, with a reason. A person then decides. Examples: no clear invoice number, an unknown supplier, the same supplier and amount within 90 days. The full list is in [server/README.md](../server/README.md#why-a-line-is-held).

Before an approver signs, their browser works out the code of the list by itself and asks the contract where each supplier is paid. If the server shows one list and asks for a signature on another, the browser refuses.

## Money that comes in

A customer opens the page `/pay`, types the reference and the amount from the invoice, and gets a code to scan or a link for any Stellar wallet. The payment carries the reference. It arrives in a small receiving account and is moved to the contract within about 20 seconds. The next statement lists it with its reference, and the accounting system closes the invoice. A reference with check digits (RF...) is checked twice for typing mistakes.

## Suppliers without a wallet

A supplier opens its private link and uses a fingerprint, face or screen lock. That makes a wallet that is itself a small contract. There is nothing to install, and the company pays the network fees. A backup opens it when the phone is lost; without a backup the server lets at most 100.00 be in it. See [wallet/README.md](../wallet/README.md). A supplier that has a Stellar address gives that instead.

## Salaries

When the file marks payments as salaries, the text of the line, such as "Salary September 2026", stands in the place of the invoice number, so each person is paid once for each text. The statement books them as one sum without names, as banks do. The amounts and addresses themselves are public on the ledger.

## If something breaks

The server writes a payment down before sending it. After a crash it asks the contract what was really paid, and does not trust its own notes. If its database is lost, uploading the old files again brings back which lines were paid.

One file must never be lost: `server/data/company.json`. It holds the company's secret. With another secret, paid invoices look new.

## What it cannot do

- It cannot tell whether an invoice is honest, or whether a clerk typed the wrong number. The same invoice under a really different number looks new.
- The page that checks the list comes from the same server. Someone who can replace that page can cheat an approver. See [SECURITY.md](../SECURITY.md).
- It gives a statement, and not every accounting system can read one. Two that can, unchanged, are tested in [tests/accounting](../tests/accounting/README.md).

The exact functions, codes and errors are in [contract/INTERFACE.md](../contract/INTERFACE.md).
