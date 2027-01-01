# Security

**This is test software. No outside expert has checked it. Do not use it with real money.** What has to happen first: [the way to real money](docs/real-money.md).

## Report a problem

Please do not open a public issue for something that could be used to steal or to pay twice. On this repository's page choose *Security*, then *Report a vulnerability*. Say what you did, what happened and what you expected. Never send a real key, password or bank file.

If that button is missing, open an issue that says only "please contact me about security", without details.

## Who has to be trusted

| If this one is dishonest or hacked | What they can do | What stops them |
|---|---|---|
| Our server, also with a web page of its own | Stop working, or show wrong names. It cannot pay, let a supplier in, or get a signature that counts | The contract wants two signatures from each person: of the wallet, and of the key that the company's own page keeps. That page comes from another address and works out itself what is signed. `tests/wallet/run.py` plays a server that sends approvers a page of a thief |
| The place that the pages come from | Everything that approvers and colleagues can do | Choose a host that has nothing to do with the server. `pages/` is in this repository, so anybody can compare it |
| A clerk | Upload a false invoice | Only an approver who looks |
| One approver | Alone release up to the limit (1000.00 in each 24 hours) to suppliers that someone else ordered from, also save up several days' approvals and pay them at once. Pause payments | The limit. Set it to what you can afford to lose. For a supplier they ordered from themselves, the contract wants another approver. They cannot let a supplier in without the supplier signing. They can give anybody a new password and sign in as them: the log says so, and a new browser signs nothing before two approvers let it in |
| Two approvers together | Everything | Nothing. Choose them with care |
| A colleague who orders | Let a wrong supplier in, by sending the link to a thief | The contact is saved with the order, before the bill comes. A later order lets nobody in. A colleague who still sends the link to somebody else lets that one in, and approvers see who it was |
| Whoever sets the company up | Name wrong people | Before you put money in, compare the page People with everybody |
| A supplier | Choose where their own money goes. Pay others with an approved bill, which locks that money in the account until the bill's day, up to the limit that two approvers set for this supplier (nothing at the start). A cancel stops the rest of the bill, every part that still waits for its money, and every new part, also when the bill is approved again. It does not take back a part that is locked already. Come back with a second account, contact and name, and send a paid invoice again | A colleague must have ordered from that second one too. The server holds a known invoice number when the name or the amount is close. If all differ, it looks new |

Have three approvers. With two, a lost wallet or browser cannot be replaced.

## Known weak points

- **"Paid once" holds within one currency account.** Dollars and euros are two contracts, and each refuses what it paid itself. That a bill paid in one waits in the other is a check by the server alone. A hacked server could get the same invoice paid once in each, if approvers sign it in both.
- A link that makes a wallet for a company further down the chain lets whoever opens it first say where that company is paid. Send it as you would send your own bank details. The payer sees the address before it signs.
- A person without a wallet app keeps the key in the browser. Whoever can use that browser can sign as that person, so give each person an own login on a shared computer.
- The guided demo and practice mode keep demo keys in the browser, and the guided demo's pages come from the same computer as its server.
- The key of a page lies in the browser's storage. Alone it can say who ordered, for a colleague without a wallet; it can approve nothing.
- The company secret in `server/data/company.json` must be kept private and backed up. Without it, paid invoices look new. The browsers of the company's people receive it when they sign.
- The server speaks plain HTTP and listens only on your own computer. Do not open it to a network without HTTPS in front.
- The guided demo has no sign-in. It refuses to run on anything but your own computer.
- A supplier's private link stays open as the list of its paid bills. Who has the link can read them, and can change nothing.
- Amounts, times, Stellar addresses and the references that customers write are public on the ledger.
- Whoever asks the payment page for a transaction sees in it the amounts of the approved bills that it would pay. They stand on the ledger anyway once they are paid. Names and invoice numbers are not in it.
- The payment page shows the customer where to pay. A hacked server could show another address there, as any website could.

## Keys and secrets in this repository

There are none. Tests make their own throwaway keys. Each push is scanned with the standard rules and one for Stellar secret keys, see `.github/workflows/secrets.yml` and `.gitleaks.toml`.
