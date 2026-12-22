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
