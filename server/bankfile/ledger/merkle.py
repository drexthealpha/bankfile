"""The batch hash that approvers sign. The formula is fixed by contract/INTERFACE.md."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import TYPE_CHECKING

from stellar_sdk import scval

if TYPE_CHECKING:
    from . import PayLine

UNITS_PER_CENT = 100_000  # a Stellar asset has 7 decimals


def leaf(
    keys: Sequence[bytes], seq: int, payee: bytes, amount: int, payee_address_xdr: bytes, token_xdr: bytes, due: int = 0
) -> bytes:
    return hashlib.sha256(
        b"\0"
        + len(keys).to_bytes(4, "big")
        + b"".join(keys)
        + seq.to_bytes(4, "big")
        + payee
        + amount.to_bytes(16, "big", signed=True)
        + due.to_bytes(8, "big")
        + payee_address_xdr
        + token_xdr
    ).digest()


def line_leaf(line: PayLine, token: str) -> bytes:
    """The leaf of one payment line. The browser works out the same value in pages/check.js."""
    return leaf(
        line.keys,
        line.seq,
        line.payee,
        line.cents * UNITS_PER_CENT,
        scval.to_address(line.address).to_xdr_bytes(),
        scval.to_address(token).to_xdr_bytes(),
        line.due,
    )


def code_message(contract: str, payee: bytes, address: str) -> bytes:
    """What the holder of a private link signs with its code: pay this supplier of this company at this address."""
    return scval.to_address(contract).to_xdr_bytes() + payee + scval.to_address(address).to_xdr_bytes()


def _levels(leaves: list[bytes]) -> list:
    levels = [list(leaves)]
    while len(levels[-1]) > 1:
        row = levels[-1]
        levels.append([_node(*row[i : i + 2]) for i in range(0, len(row), 2)])
    return levels


def _node(left: bytes, right: bytes | None = None) -> bytes:
    if right is None:
        return left  # an odd last node moves up unchanged
    return hashlib.sha256(b"\1" + min(left, right) + max(left, right)).digest()


def root(leaves: list[bytes]) -> bytes:
    return _levels(leaves)[-1][0]


def proof(leaves: list[bytes], index: int) -> list:
    """Sibling hashes from the leaf up."""
    result = []
    for row in _levels(leaves)[:-1]:
        if index ^ 1 < len(row):
            result.append(row[index ^ 1])
        index //= 2
    return result
