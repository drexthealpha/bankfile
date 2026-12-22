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
