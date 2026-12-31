"""The number in an invoice's address: the payment reference itself, packed into 64 bits. Nothing is stored for it."""

from __future__ import annotations

import re

DIGITS = "0123456789"
CAPITALS = DIGITS + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SETS = ((CAPITALS + "-/", 12, ""), (CAPITALS, 12, "RF"), (DIGITS, 18, ""), (DIGITS, 18, "RF"))  # letters, most, prefix


def pack(reference: str) -> int:
    """None when it is too long. 0 stands for no reference. Letters count from 1, so that leading zeros stay."""
    body, start = reference[4:], 0
    prefix = "RF" if reference == "RF" + _check(body) + body else ""
    body = body if prefix else reference.upper()
    for letters, most, before in SETS:
        if before == prefix and len(body) <= most and set(body) <= set(letters):
            return start + _number(body, letters)
        start += _size(letters, most)
    found = re.fullmatch(r"(\w{1,5})([-/])(\d{4})\2(\d{1,6})", body, re.A)  # INV/2026/000001
    if found and "_" not in body:
        name, sign, year, count = found.groups()
        number = "-/".index(sign) * _size(CAPITALS, 5) + _number(name, CAPITALS)
        return start + number * _size(DIGITS, 10) + _number(year + count, DIGITS)


def unpack(number: int) -> str:
    """Empty when it holds no reference: anyone can make up a number."""
    asked = number
    for letters, most, prefix in SETS:
        if number < _size(letters, most):
            body = _text(number, letters)
            return prefix and body and prefix + _check(body) + body or body
        number -= _size(letters, most)
    number, count = divmod(number, _size(DIGITS, 10))
    which, name = divmod(number, _size(CAPITALS, 5))
    sign, digits = "-/"[which % 2], _text(count, DIGITS)
    text = _text(name, CAPITALS) + sign + digits[:4] + sign + digits[4:]
    return text if pack(text) == asked else ""


def _number(text: str, letters: str) -> int:
    number = 0
    for letter in text:
        number = number * len(letters) + letters.index(letter) + 1
    return number


def _text(number: int, letters: str) -> str:
    text = ""
    while number:
        number, letter = divmod(number - 1, len(letters))
        text = letters[letter] + text
    return text


def _size(letters: str, most: int) -> int:
    return sum(len(letters) ** n for n in range(most + 1))


def _check(body: str) -> str:
    """The check digits of ISO 11649."""
    return (
        f"{98 - int(''.join(str(int(c, 36)) for c in body + 'RF00')) % 97:02}"
        if body.isascii() and body.isalnum()
        else ""
    )
