# Pass mark, written before any test run (2026-12-22T08:50:23Z)

Testnet only. The passkey device is Chromium's WebDriver virtual authenticator, a test device, on our own local page.
It is not a phone. A pass proves the software path, not that a person or a real phone manages it.

PASS needs all of:
1. From a private link, a contract wallet is created with a passkey. The supplier has no app, seed phrase or lumens.
2. The same passkey signs link_payee on the real BankFile contract, a company approver signs too, and payee() returns the wallet.
3. BankFile pays a normal asset token contract balance into the wallet.
4. The passkey spends it: balance falls, recipient's rises by the same amount.
5. A wrong passkey is refused by the chain, with the same transaction accepted when the right passkey signs it.
6. The sponsor pays every fee; the wallet's lumen balance is 0 throughout.
7. The sponsor refuses a call that is not on its short list.
Unedited library, licence recorded. Seconds and lumens measured, supplier steps counted.
Reported either way (no pass mark): lost phone, second passkey, domain change, localhost, plain IP, LAN http, self-signed https.
FAIL if any of 1 to 7 fails or needs the library edited. PARTIAL if it works only on localhost.

# Pass mark for the backup round, written before any run (2026-12-22T09:34:50Z)

Testnet, simulated passkey device, our own local pages. PASS needs all of:
1. Recovery key: made in the browser, shown once, on the printed sheet, in no request body and in no browser storage.
2. Phone lost and our server switched off: the backup alone, from a saved file, moves money out.
3. Server name changed: the old passkey no longer works; the backup alone moves money out.
4. In both cases the backup adds a new passkey, and the new passkey spends.
5. The same for a supplier who uses an existing Stellar wallet as the backup (a throwaway key stands in for the wallet app).
6. A wrong backup is refused by the page and, sent anyway, by the chain.
7. The company cannot be a signer: a rule naming its keys is refused.
8. Supplier skips the backup: the page says what can be lost, and a payment that would leave more than X in the wallet is held.
9. Invites: survive a restart, one wallet and one confirmation each, expire, stored only as a hash, one supplier each, a new one cancels the old.
10. A linked supplier's new address goes through request_change by two approvers and the wait; a new link is refused.
The seven checks in PASSMARK.md must still pass. Extra seconds and lumens reported. Any miss is a FAIL and is reported.
