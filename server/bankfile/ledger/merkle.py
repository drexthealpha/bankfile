"""The batch hash that approvers sign. The formula is fixed by contract/INTERFACE.md."""

import hashlib

from stellar_sdk import scval

UNITS_PER_CENT = 100_000  # a Stellar asset has 7 decimals


def leaf(keys, seq, payee, amount, payee_address_xdr, token_xdr, due=0):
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


def line_leaf(line, token):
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


def code_message(contract, payee, address):
    """What the holder of a private link signs with its code: pay this supplier of this company at this address."""
    return scval.to_address(contract).to_xdr_bytes() + payee + scval.to_address(address).to_xdr_bytes()


def _levels(leaves):
    levels = [list(leaves)]
    while len(levels[-1]) > 1:
        row = levels[-1]
        levels.append([_node(*row[i : i + 2]) for i in range(0, len(row), 2)])
    return levels


def _node(left, right=None):
    if right is None:
        return left  # an odd last node moves up unchanged
    return hashlib.sha256(b"\1" + min(left, right) + max(left, right)).digest()


def root(leaves):
    return _levels(leaves)[-1][0]


def proof(leaves, index):
    """Sibling hashes from the leaf up."""
    result = []
    for row in _levels(leaves)[:-1]:
        if index ^ 1 < len(row):
            result.append(row[index ^ 1])
        index //= 2
    return result
