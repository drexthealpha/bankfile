"""Account numbers and amounts, exactly as a bank file writes them. Nothing here rounds."""

import re
from decimal import Decimal

CENTS = 100


def normal_account(text: str) -> str:
    return "".join((text or "").split()).upper()


def iban_ok(iban: str) -> bool:
    """Format and check digits (ISO 7064 mod 97-10). It cannot tell whether the account exists."""
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", iban):
        return False
    return _check_digits_fit(iban)


def _check_digits_fit(text: str) -> bool:
    return int("".join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


def creditor_reference(text: str) -> str:
    """The reference without spaces if it is an ISO 11649 creditor reference (RF...) with right check digits, else ""."""
    text = "".join((text or "").split()).upper()
    return text if re.fullmatch(r"RF[0-9]{2}[A-Z0-9]{1,21}", text) and _check_digits_fit(text) else ""


def one_line(text: str, length: int = 140) -> str:
    """A stranger's text made safe for a statement: XML cannot carry control characters, so they are dropped."""
    return " ".join("".join(c if c.isprintable() else " " for c in text or "").split())[:length].strip()


def to_cents(text: str) -> int | None:
    """Exact cents, or None when the text is not a plain amount with at most two decimals. Never rounds."""
    text = (text or "").strip()
    if not re.fullmatch(r"[0-9]{1,13}(\.[0-9]{1,5})?", text):
        return None
    cents = Decimal(text) * CENTS
    return int(cents) if cents == cents.to_integral_value() else None


def money(cents: int) -> str:
    sign, cents = ("-", -cents) if cents < 0 else ("", cents)
    return f"{sign}{cents // CENTS}.{cents % CENTS:02d}"
