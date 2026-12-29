"""The number that stands for an invoice in its address: the payment reference itself, packed into 64 bits.

Nothing is stored or looked up. The same reference always gives the same address, and an address can be read back.
A reference counts in letters of its set, from 1, so that leading zeros stay."""

DIGITS = "0123456789"
CAPITALS = DIGITS + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SETS = (
    (CAPITALS + "-/", 12, False),
    (CAPITALS, 12, True),
    (DIGITS, 18, False),
    (DIGITS, 18, True),
)  # True: RF and check


def pack(reference):
    """The number for a payment reference, None when it is too long. 0 stands for no reference."""
    standard, start = reference[:2] == "RF" and _check(reference[4:]) == reference[2:4], 0
    body = reference[4:] if standard else reference.upper()
    for letters, longest, rf in SETS:
        if rf == standard and len(body) <= longest and set(body) <= set(letters):
            number = 0
            for letter in body:
                number = number * len(letters) + letters.index(letter) + 1
            return start + number
        start += _size(letters, longest)
    return None


def unpack(number):
    """The payment reference in an address. "" when it holds none: anyone can make up a number."""
    for letters, longest, rf in SETS:
        if number < (size := _size(letters, longest)):
            body = ""
            while number:
                number, letter = divmod(number - 1, len(letters))
                body = letters[letter] + body
            return f"RF{_check(body)}{body}" if rf and body else body
        number -= size
    return ""


def _size(letters, longest):
    return sum(len(letters) ** n for n in range(longest + 1))


def _check(body):
    """The two check digits of ISO 11649."""
    return (
        f"{98 - int(''.join(str(int(c, 36)) for c in body + 'RF00')) % 97:02}"
        if body.isascii() and body.isalnum()
        else ""
    )
