"""The batch hash that approvers sign. The formula is fixed by contract/INTERFACE.md."""
import hashlib


def leaf(keys, seq, payee, amount, payee_address_xdr, token_xdr):
    return hashlib.sha256(b"\0" + len(keys).to_bytes(4, "big") + b"".join(keys) + seq.to_bytes(4, "big") + payee + amount.to_bytes(16, "big", signed=True)
                          + payee_address_xdr + token_xdr).digest()


def _levels(leaves):
    levels = [list(leaves)]
    while len(levels[-1]) > 1:
        row = levels[-1]
        levels.append([_node(*row[i:i + 2]) for i in range(0, len(row), 2)])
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
