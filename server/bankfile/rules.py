"""Pure payment rules: references, account numbers, amounts and the hashes that go on chain."""
import hashlib
import hmac
import re
from decimal import Decimal

from stellar_sdk import StrKey

CENTS = 100
MAX_INVOICES = 20  # the contract takes at most 20 keys in one line
# Texts that accounting systems write when there is no reference. They must not count as an invoice number.
EMPTY_REFERENCES = {"", "NOTPROVIDED", "NOTSPECIFIED", "NONE", "NA", "NULL", "UNKNOWN"}


def normal_reference(text: str) -> str:
    """Upper case, A to Z and 0 to 9 only. Returns "" when there is no usable reference."""
    ref = re.sub(r"[^A-Z0-9]", "", (text or "").upper())
    return "" if ref in EMPTY_REFERENCES else ref


def _words(text: str) -> list[str]:
    return re.findall(r"[^\s,;+&|]+", (text or "").upper())


def looks_like(text: str) -> str:
    """'none', 'one', 'many' or 'unclear': whether free text is exactly one invoice reference.

    Only a single word that holds a digit is 'one'. A wrong guess here could pay an invoice twice, so a person decides
    about everything else."""
    if not normal_reference(text):
        return "none"
    numbers = [w for w in _words(text) if re.search("[0-9]", w)]
    joined = any(sum(bool(re.search("[A-Z]", p) and re.search("[0-9]", p)) for p in w.split("/")) > 1 for w in numbers)
    if len(numbers) > 1 or joined:  # "INV-1 INV-2" or "INV-1/INV-2"
        return "many"
    return "one" if numbers and len(_words(text)) == 1 else "unclear"


SEPARATORS = (r"\s-\s", ",", ";", r"\+", "&", r"\|", r"\s/\s")


def clean_list(text: str) -> list[str]:
    """The invoice references of a text such as "G-1 - G-2", or [] unless the text is that and nothing else.

    One separator throughout, and every piece a single word that can stand alone as a reference. Shortened lists
    ("INV-1, 2"), dates, ranges of plain numbers and leftover words are not clean: a person must look."""
    used = [s for s in SEPARATORS if re.search(s, text or "")]
    if len(used) != 1:
        return []
    pieces = [p.strip() for p in re.split(used[0], text)]
    if not 2 <= len(pieces) <= MAX_INVOICES or len({normal_reference(p) for p in pieces}) < len(pieces):
        return []
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/#-]*", p) and looks_like(p) == "one" for p in pieces):
        return []
    if any(re.fullmatch(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}", p) for p in pieces):
        return []  # a date
    lettered = [bool(re.search("[A-Za-z]", p)) for p in pieces]
    if any(lettered) != all(lettered):
        return []  # "INV-1, 2"
    if not any(lettered):
        lengths = [len(normal_reference(p)) for p in pieces]
        if max(lengths) - min(lengths) > 1 or (len(pieces) == 2 and used[0] == SEPARATORS[0]):
            return []  # "1111, 12" or the range "1111 - 1113"
    return pieces


def numbers_in(text: str) -> list[str]:
    """The words that could be invoice numbers, as a suggestion for the clerk."""
    return list(dict.fromkeys(w for w in _words(text) if re.search("[0-9]", w)))


def references_in(text: str) -> set[str]:
    """Every normalised reference that could be hidden in a text: up to five neighbouring pieces, at least one digit."""
    pieces = re.findall(r"[A-Z0-9]+", (text or "").upper())
    runs = {"".join(pieces[i:j]) for i in range(len(pieces)) for j in range(i + 1, min(i + 6, len(pieces) + 1))}
    return {r for r in runs if re.search("[0-9]", r)}


def normal_account(text: str) -> str:
    return "".join((text or "").split()).upper()


def iban_ok(iban: str) -> bool:
    """Format and check digits (ISO 7064 mod 97-10). It cannot tell whether the account exists."""
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", iban):
        return False
    return int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1


def stellar_address(text: str) -> str:
    """The address if it is a valid account (G...) or contract (C...) address, else ""."""
    text = (text or "").strip()
    valid = StrKey.is_valid_ed25519_public_key(text) or StrKey.is_valid_contract(text)
    return text if valid else ""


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


def _keyed_hash(salt: bytes, label: str, *fields: str) -> bytes:
    """HMAC-SHA256 with the company secret. Each field carries its length, so fields cannot run into each other."""
    body = b""
    for field in (label, *fields):
        raw = field.encode()
        body += len(raw).to_bytes(4, "big") + raw
    return hmac.new(salt, body, hashlib.sha256).digest()


def payment_key(salt: bytes, company: str, supplier: str, reference: str) -> bytes:
    """One invoice of one supplier. File number, line order, payment id and amount are left out on purpose."""
    ref = normal_reference(reference)
    if not ref:
        raise ValueError("a payment key needs an invoice reference")
    return _keyed_hash(salt, "key", company, supplier, ref)


def payee_hash(salt: bytes, company: str, supplier: str) -> bytes:
    return _keyed_hash(salt, "payee", company, supplier)
