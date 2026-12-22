# Supplier wallet with a passkey and a backup

A supplier opens a private link, uses a fingerprint, face or screen lock, and has a contract wallet on Stellar testnet that the company can pay. No app and no lumens. A backup, held only by the supplier, opens the wallet if the phone or the website is gone.

The company's server (`../server`) serves these pages, keeps the private links, pays the network fees and applies the limit without a backup. **Nothing here needs to be built or started:** the built pages are in `built/`, and the server needs only Python.

| File | What it does |
|---|---|
| `page/wallet.js` | The wallet itself: make, back up, link, spend |
| `page/index.html`, `app.js`, `page.css` | The supplier's page |
| `page/recover.html`, `recover.js` | Recovery, as one file that works when saved and opened without any server |
| `built/` | What the server serves, made by `build.mjs` |
| `../server/bankfile/wallets.py` | Limit without a backup, and the short list of calls the company pays for |

## How `built/` was made

`npm ci && npm run build` with Node.js 22.23 and esbuild 0.28.2, from `page/` and the exact versions in `package-lock.json`. The packages are unedited, only joined and shortened. `built/SHA256SUMS` lists every file, and the server's tests compare it. `sh rebuild.sh` builds again in a new folder and compares byte for byte. Licences of everything inside: `built/LICENSES.txt`.

| Package | Version | Licence |
|---|---|---|
| smart-account-kit | 0.11.1 | Apache-2.0 |
| smart-account-kit-bindings | 0.6.0 | MIT |
| @stellar/stellar-sdk | 17.5.0 | Apache-2.0 |
| @simplewebauthn/browser | 13.3.0 | MIT |

The wallet and signature-checking contracts are OpenZeppelin's (MIT), already uploaded to testnet by the library's makers. Their ids are in `../server/bankfile/ledger/passkeys.py`.

## The supplier's backup

Chosen at sign-up, or later from the wallet page:

* **Recovery key.** Made in the browser, shown once, printable. Our code never sends or stores it.
* **A Stellar wallet the supplier already has.** Its address is added; recovery is one ordinary signature in that wallet.
* **None.** The page says what can be lost, and the server holds a payment that would leave more than the company's limit in the wallet.

A second device's passkey is not offered: it stops working with the first one when the website's name changes.

The backup sits on its own rule in the wallet, so it can act alone. The server refuses to pay for a backup that names the company's own keys.

## Limits

* The website serves the sign-up page, so a dishonest or hacked server could serve a page that copies the recovery key. A supplier who will not accept that should use an existing Stellar wallet as the backup.
* The limit without a backup is a rule of the server; the contract does not enforce it.
* We cannot see whether the supplier kept the recovery key. The page asks for its last 6 letters.
* Recovery pays its own network fee, so on a real network the backup's account needs some lumens.
* If the phone's passkey and the backup are both lost, the money is lost.
* A phone needs the site on HTTPS with a real name. `localhost` works only on the same computer.
* The library refuses to open a wallet with a passkey added later, in a fresh browser. The recovery page does it instead.
* An approver must confirm by phone that the supplier made the wallet. The link alone does not prove who opened it.
* The wallet library's makers say it has had no independent security audit.
* Tested with Chromium's virtual authenticator, a test device. No real phone, finger or face was used.

## Test

`./test.sh` rebuilds and compares the pages, then plays suppliers against the real server and contract on testnet, about 7 minutes. It needs Node.js 22.12+, Python 3.11+ and Chrome or Chromium. It prints each claim with PASS or FAIL. Links, limits and refusals are also tested without a network in `../server/tests/test_wallets.py`.
