# Other people's work

Our own code is under [Apache-2.0](LICENSE). What is listed here keeps its own licence. All of these licences allow use together with Apache-2.0; none requires our code to change its licence. This is our reading, not legal advice.

## Copied into this repository

| What | Where | Licence |
|---|---|---|
| Stellar JavaScript library 17.5.0, unchanged. It contains smaller libraries under MIT | `server/bankfile/static/stellar-sdk-17.5.0.min.js` | Apache-2.0, [text](server/bankfile/static/stellar-sdk.LICENSE) |
| Varial's page library `@stellar/freighter-api` 6.0.1, the same bytes as `build/index.min.js` in the package on npm | `server/bankfile/static/freighter-api-6.0.1.min.js` | Apache-2.0, [text](LICENSE) |
| Wallet library smart-account-kit and what it needs, joined into two files | `wallet/built/wallet.js`, `wallet/built/recover.html` | Apache-2.0, MIT and others, [every text](wallet/built/LICENSES.txt) |
| ISO 20022 message definitions, unofficial copies | [server/bankfiles/schemas](server/bankfiles/schemas/README.md) | The rights stay with the organisations that wrote them. ISO 20022 gives a [free licence to use what it publishes](https://www.iso20022.org/intellectual-property-rights). **Not Apache-2.0** |
| Five public sample payment files | [tests/files/kept](tests/files/SOURCES.md) | Apache-2.0, MIT and BSD-2-Clause, texts in `tests/files/kept/licences/` |

## Downloaded when you install or build

| Part | Packages | Licences |
|---|---|---|
| Server | Flask, lxml | BSD-3-Clause |
| | stellar-sdk | Apache-2.0 |
| | waitress | ZPL-2.1 |
| | segno | BSD-3-Clause |
| | what these need in turn | MIT, BSD, Apache-2.0, PSF-2.0, MIT-0; certifi is MPL-2.0 |
| Contract | soroban-sdk, and ed25519-dalek for tests | Apache-2.0; BSD-3-Clause |
| | what these need in turn | MIT, Apache-2.0, BSD-3-Clause; one also Unicode-3.0 |
| Wallet | smart-account-kit, @stellar/stellar-sdk | Apache-2.0 |
| | @simplewebauthn/browser, smart-account-kit-bindings, esbuild | MIT |
| | what these need in turn | MIT, Apache-2.0, BSD-3-Clause |

The two accounting systems in [tests/accounting](tests/accounting/README.md) are only downloaded and run when you start those scripts. They keep their makers' licences (GPL-3.0, LGPL-3.0 and AGPL-3.0) and are not part of this software.

The wallet also calls contracts from OpenZeppelin (MIT) that its library's makers put on testnet. They are not copied here.

Read from the packages themselves on 22 December 2026.
