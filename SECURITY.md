# Security

**This is test software. No outside expert has checked it. Do not use it with real money.**

## Report a problem

Please do not open a public issue for something that could be used to steal or to pay twice. On this repository's page choose *Security*, then *Report a vulnerability*. Say what you did, what happened and what you expected. Never send a real key, password or bank file.

If that button is missing, open an issue that says only "please contact me about security", without details.

## Who has to be trusted

| If this one is dishonest or hacked | What they can do | What stops them |
|---|---|---|
| Our server | Show wrong things, or stop working. It cannot pay without approvals | The contract, and the check in the approver's browser |
| Our server, with a replaced web page | Trick approvers into signing a wrong list | **Nothing here yet.** The page would have to come from somewhere else |
| A clerk | Upload a false invoice | Only an approver who looks |
| One approver | Alone release up to the limit (1000.00 in each 24 hours) to suppliers that someone else confirmed, also save up several days' approvals and pay them at once. Pause payments | The limit. Set it to what you can afford to lose. For a supplier they confirmed themselves, the contract wants another approver |
| Two approvers together | Everything | Nothing. Choose them with care |
| A supplier | Only choose where their own money goes | |

Have three approvers. With two, a lost or stolen key cannot be replaced.

## Known weak points

- The guided demo and practice mode keep demo keys in the browser. Anyone who can use that browser can use them. Otherwise approvers sign with their own wallet.
- The company secret in `server/data/company.json` must be kept private and backed up. Without it, paid invoices look new. Approvers' browsers receive it when they sign.
- The server speaks plain HTTP and listens only on your own computer. Do not open it to a network without HTTPS in front.
- The guided demo has no sign-in. It refuses to run on anything but your own computer.
- The fingerprint wallet uses a library that its makers say has had no outside check.
- Amounts, times, Stellar addresses and the references that customers write are public on the ledger.
- What customers pay waits about 20 seconds in an account that the server's key can move, then goes to the contract.

## Keys and secrets in this repository

There are none. Tests make their own throwaway keys. Each push is scanned with the standard rules and one for Stellar secret keys, see `.github/workflows/secrets.yml` and `.gitleaks.toml`.
