# Supplier wallet with a passkey and a backup

A supplier opens a private link, uses a fingerprint, face or screen lock, and has a contract wallet on Stellar testnet that the company can pay. No app and no lumens. A backup, held only by the supplier, opens the wallet if the phone or the website is gone.

The company's server (`../server`) keeps the private links, pays the network fees and applies the limit without a backup. The wallet library is smart-account-kit 0.11.1 (Apache-2.0), unedited.

| File | What it does |
|---|---|
| `src/wallet/wallet.js` | The wallet itself: make, back up, link, spend, and send to the bank |
| `src/pages/supplier.tsx` | The supplier's page |
| `src/wallet/recover.html`, `recover.js` | Recovery, as one file that works when saved and opened without any server |
| `../server/bankfile/wallets.py` | Limit without a backup, and the short list of calls the company pays for |

The wallet and signature-checking contracts are OpenZeppelin's (MIT), already uploaded to testnet by the library's makers. Their ids are in `../server/bankfile/ledger/passkeys.py`.

## The supplier's backup

Offered on the wallet page as soon as the wallet is made:

* **Recovery key.** Made in the browser, shown once, printable. Our code never sends or stores it.
* **None.** The page says what can be lost, and the server holds a payment that would leave more than the company's limit in the wallet.

A second device's passkey is not offered: it stops working with the first one when the website's name changes.

The backup sits on its own rule in the wallet, so it can act alone. The server refuses to pay for a backup that names the company's own keys.

## Limits

* Whoever controls the place that the pages come from could serve a page that copies the recovery key. The company's server cannot. A supplier who will not accept that should be paid in an existing Stellar wallet.
* The limit without a backup is a rule of the server; the contract does not enforce it.
* We cannot see whether the supplier kept the recovery key. The page asks for its last 6 letters.
* Recovery pays its own network fee, so on a real network the backup's account needs some lumens.
* If the phone's passkey and the backup are both lost, the money is lost.
* A phone needs the site on HTTPS with a real name. `localhost` works only on the same computer.
* The library refuses to open a wallet with a passkey added later, in a fresh browser. The recovery page does it instead.
* The link proves only that its holder reads the contact of the order.
* The wallet library's makers say it has had no independent security audit.
* Tested with Chromium's virtual authenticator, a test device. No real phone, finger or face was used.

## Test

`python tests/passkey/run.py CHROME FOLDER` plays suppliers against the real server and contract on testnet, about 7 minutes. With `bank` after it, it pays one invoice in USDC and sends the money to the bank. Links, limits and refusals are also tested without a network in `../server/tests/test_wallets.py`.
