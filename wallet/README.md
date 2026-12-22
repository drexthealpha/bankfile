# Supplier wallet with a passkey

A supplier opens a private link, uses a fingerprint, face or screen lock twice, and has a contract wallet on Stellar testnet that the company can pay. No app, seed phrase or lumens. The company's server pays the network fees.

| File | What it does |
|---|---|
| `sponsor.py` | Private links, link request, fee payer with a short list of allowed calls |
| `page/` | The supplier's page |
| `test/` | End to end test on testnet, pass mark, and the last run's output |

## Run the test

Needs Python with `stellar-sdk` 17, Node.js 22.12+, Chromium, a chromedriver of the same version, and the built contract (`../contract/build.sh`).

```sh
npm install
npm run build
python test/run.py <chromedriver> <chromium> dist/app.js ../contract/wasm/bankfile.wasm <empty temp folder>
```

It makes its own throwaway testnet keys. The passkey device is Chromium's WebDriver virtual authenticator, a test device, not a phone.

## Limits

* The page must be on HTTPS with a real name. `localhost` works only on the same computer. A bare IP address or plain http does not work.
* A passkey belongs to the page's host name. If the name changes, wallets made there cannot be opened at the new one.
* One passkey, one wallet. If the passkey is lost and was not synced by the phone, the money in the wallet is lost.
* Invites are kept in memory. A restart loses them, so this is not ready for use as it is.
* The approver must confirm by phone that the supplier made the wallet. The link alone does not prove who opened it.
* The wallet library's own makers say it has had no independent security audit.

## Used unedited

| Package | Version | Licence |
|---|---|---|
| smart-account-kit | 0.11.1 | Apache-2.0 |
| smart-account-kit-bindings | 0.6.0 | MIT |
| @stellar/stellar-sdk | 17.5.0 | Apache-2.0 |
| @simplewebauthn/browser | 13.3.0 | MIT |

The wallet and passkey-checking contracts are OpenZeppelin's (MIT), already uploaded to testnet by the library's makers. Their ids are at the top of `sponsor.py`.
