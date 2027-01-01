"""Where the test network is, and the numbers every part of the Stellar code shares. network.json is the one place for the
addresses of the network; the pages are built with it too."""

from __future__ import annotations

import json
from pathlib import Path

from . import merkle

NETWORK = json.loads(Path(__file__).with_name("network.json").read_text())

RPC = NETWORK["rpc"]
FRIENDBOT = NETWORK["friendbot"]  # gives free test lumens; exists only on the test network
PASSPHRASE = NETWORK["passphrase"]
UNITS_PER_CENT = merkle.UNITS_PER_CENT
LUMEN = 10**7  # stroops
BASE_FEE = 10_000
MAX_FEE = 2**32 - 1  # stroops, the most that a plain transaction can carry
SEND_SECONDS = 60
LEDGERS_PER_DAY = 17_280


def lumens(stroops: int) -> str:
    """A short text such as 0.08, 13.8 or 2057."""
    value = stroops / LUMEN
    return f"{value:.2f}" if value < 10 else f"{value:.1f}" if value < 100 else f"{value:.0f}"


# Circle's own coins on the test network, from Circle's pages: developers.circle.com/stablecoins/usdc-contract-addresses
# and /eurc-contract-addresses. The issuer is part of it, because anybody can issue a coin that is called USDC.
CIRCLE = {
    "USDC": "USDC:GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5",
    "EURC": "EURC:GB3Q6QDZYTHWT7E5PVS3W7FUT5GVAFC5KSZFFLPU25GO7VTC3NM2ZTVO",
}
# Carries one payment through several companies' contracts: contract/client/tests/relay. It holds nothing and has no owner.
RELAY = "CCYNGJFNHY2U6O23AZNCIMFFGMCYZC46RO77V3W53NB3YRPAKRIXDR22"
# Stellar's own test service for payouts to a bank. It takes 1 to 10 at a time.
BANK_SERVICE = {"USDC": "testanchor.stellar.org"}
