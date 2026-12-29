"""The number in an invoice's address: the payment reference itself, packed into 64 bits. Nothing is stored for it."""

DIGITS = "0123456789"
CAPITALS = DIGITS + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SETS = ((CAPITALS + "-/", 12, ""), (CAPITALS, 12, "RF"), (DIGITS, 18, ""), (DIGITS, 18, "RF"))  # letters, most, prefix


def pack(reference):
    """None when it is too long. 0 stands for no reference. Letters count from 1, so that leading zeros stay."""
    body, start = reference[4:], 0
    prefix = "RF" if reference == "RF" + _check(body) + body else ""
    body = body if prefix else reference.upper()
    for letters, most, before in SETS:
        if before == prefix and len(body) <= most and set(body) <= set(letters):
            number = 0
            for letter in body:
                number = number * len(letters) + letters.index(letter) + 1
            return start + number
        start += _size(letters, most)


def unpack(number):
    """Empty when it holds no reference: anyone can make up a number."""
    for letters, most, prefix in SETS:
        if number < _size(letters, most):
            body = ""
            while number:
                number, letter = divmod(number - 1, len(letters))
                body = letters[letter] + body
            return prefix and body and prefix + _check(body) + body or body
        number -= _size(letters, most)
    return ""


def _size(letters, most):
    return sum(len(letters) ** n for n in range(most + 1))


def _check(body):
    """The check digits of ISO 11649."""
    return (
        f"{98 - int(''.join(str(int(c, 36)) for c in body + 'RF00')) % 97:02}"
        if body.isascii() and body.isalnum()
        else ""
    )
