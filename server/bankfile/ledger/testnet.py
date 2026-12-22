"""Where the test network is, and the numbers every part of the Stellar code shares."""

from stellar_sdk import Network

from . import merkle

RPC = "https://soroban-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org"  # gives free test lumens; exists only on the test network
PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE
UNITS_PER_CENT = merkle.UNITS_PER_CENT
LUMEN = 10**7  # stroops
BASE_FEE = 10_000
MAX_FEE = 2**32 - 1  # stroops, the most that a plain transaction can carry
SEND_SECONDS = 60
LEDGERS_PER_DAY = 17_280


def lumens(stroops):
    """A short text such as 0.08, 13.8 or 2057."""
    value = stroops / LUMEN
    return f"{value:.2f}" if value < 10 else f"{value:.1f}" if value < 100 else f"{value:.0f}"
