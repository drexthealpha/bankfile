"""Pure payment rules: references, account numbers, amounts and the hashes that go on chain."""

import hashlib
import hmac
import re
from pathlib import Path

from stellar_sdk import StrKey

from bankfiles.values import (  # noqa: F401  (rules for our callers)
    creditor_reference,
    iban_ok,
    money,
    normal_account,
    one_line,
    to_cents,
)

MAX_INVOICES = 20  # the contract takes at most 20 keys in one line
# Texts that accounting systems write when there is no reference. They must not count as an invoice number.
WORDS = {
    word
    for line in Path(__file__).with_name("invoice_words.txt").read_text("utf-8").splitlines()
    if not line.startswith("#")
    for word in line.split()
}
EMPTY_REFERENCES = {"", "NOTPROVIDED", "NOTSPECIFIED", "NONE", "NA", "NULL", "UNKNOWN"}


def normal_reference(text: str) -> str:
    """Upper case, A to Z and 0 to 9 only. Returns "" when there is no usable reference."""
    ref = re.sub(r"[^A-Z0-9]", "", (text or "").upper())
    return "" if ref in EMPTY_REFERENCES else ref


# Words at the start of a number that some people write and others leave out. The same list stands in
# pages/check.js, contract/testnet/bankfile_client.py and contract/INTERFACE.md.
IN_FRONT = (
    "INVOICE|INV|BILL|RECHNUNG|RG|FACTURE|FACTURA|FATTURA|FATURA|FACTUUR|FAKTUUR|FAKTURA|NUMBER|NUMMER|NUM|NO|NR|REF"
)


def same_number(text: str) -> str:
    """What stays the same however an invoice number is written: "INV-2026/0417", "inv 2026/0417" and "2026/0417" are one
    invoice, and so are "INV-7O3" and "703". Two different invoices that end up alike need a second person, no more."""
    ref = re.sub(rf"^(?:{IN_FRONT})+(?=[0-9])", "", normal_reference(text)).translate(str.maketrans("OIL", "011"))
    return re.sub(r"^0+(?=.)", "", ref)


def nearly(one: str, other: str) -> bool:
    """Whether two invoice numbers may be one, written by hand twice: "INV-2026/0417" and "417", "INV-26/417", "0417/2026"
    or "SINV-2026/417". A year may be missing or short, zeros and order do not count, letters may be left out, and
    words such as INV, RG and BILL are one."""
    letters = [re.sub(rf"^(?:{IN_FRONT})+", "", re.sub(r"[^A-Z]", "", t.upper())) for t in (one, other)]
    numbers = [sorted(map(int, re.findall(r"(?<![0-9])20[0-9]{2}(?=[0-9]{2})|[0-9]+", t))) for t in (one, other)]
    years = [{n for n in found if 2000 <= n < 2100} for found in numbers]
    rest = [
        [n for n in found if n not in mine and n + 2000 not in others]
        for found, mine, others in zip(numbers, years, years[::-1])
    ]
    same = rest[0] == rest[1] != [] and (years[0] == years[1] or not years[0] or not years[1])
    return same and (letters[0] in letters[1] or letters[1] in letters[0])


def _words(text: str) -> list[str]:
    return re.findall(r"[^\s,;+&|]+", (text or "").upper())


def looks_like(text: str) -> str:
    """'none', 'one', 'many' or 'unclear': whether free text is exactly one invoice reference.

    'one' is a single word that holds a digit, alone or after ordinary words such as "Invoice no.". A wrong guess here
    could pay an invoice twice, so a person decides about everything else."""
    if not normal_reference(text):
        return "none"
    numbers = [w for w in _words(text) if re.search("[0-9]", w)]
    joined = any(sum(bool(re.search("[A-Z]", p) and re.search("[0-9]", p)) for p in w.split("/")) > 1 for w in numbers)
    if len(numbers) > 1 or joined:  # "INV-1 INV-2" or "INV-1/INV-2"
        return "many"
    return "one" if _single(text) else "unclear"


def _single(text):
    """The one number in a text that says nothing else, or ""."""
    words = _words(text)
    numbers = [w for w in words if re.search("[0-9]", w)]
    before = [w.lower().strip(".:-#") for w in words[:-1]]
    if len(numbers) != 1 or words[-1] != numbers[0] or any(w and w not in WORDS for w in before):
        return ""
    number = numbers[0]
    if re.fullmatch(DATE, number) or re.search(r"\+\s*\d", text):
        return ""
    if before and re.fullmatch(r"(19|20)\d\d|0\d+/\d{5,}", number):
        return ""  # "Rechnung 2026" is a year, "030/1234567" a telephone number
    return number


def the_number(text: str) -> str:
    """The invoice number of a text that names one: without the ordinary words before it, if there are any."""
    if not _single(text):
        return text
    return text.split()[-1].strip(",;+&|") if len(text.split()) > 1 else text


DATE = r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}"
SEPARATORS = (r"\s-\s", ",", ";", r"\+", "&", r"\|", r"\s/\s")


def clean_list(text: str) -> list[str]:
    """The invoice references of a text such as "G-1 - G-2", or [] unless the text is that and nothing else.

    One separator throughout, and every piece a single word that can stand alone as a reference. Shortened lists
    ("INV-1, 2"), dates, ranges of plain numbers and leftover words are not clean: a person must look."""
    used = [s for s in SEPARATORS if re.search(s, text or "")]
    if len(used) != 1:
        return []
    pieces = [p.strip() for p in re.split(used[0], text)]
    if not 2 <= len(pieces) <= MAX_INVOICES or len({same_number(p) for p in pieces}) < len(pieces):
        return []
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/#-]*", p) and looks_like(p) == "one" for p in pieces):
        return []
    lettered = [bool(re.search("[A-Za-z]", p)) for p in pieces]
    if any(lettered) != all(lettered):
        return []  # "INV-1, 2"
    if not any(lettered):
        lengths = [len(normal_reference(p)) for p in pieces]
        if max(lengths) - min(lengths) > 1 or (len(pieces) == 2 and used[0] == SEPARATORS[0]):
            return []  # "1111, 12" or the range "1111 - 1113"
    return pieces


def invoices_of(reference: str, shape: str) -> list[str]:
    """The invoice numbers that a line pays, one payment key for each. None while a person must still decide."""
    return {"one": [the_number(reference)], "list": clean_list(reference)}.get(shape, [])


def inside_range(text: str, number: str) -> bool:
    """Whether a list of two such as "INV-1 - INV-3" could mean a range with `number` between its ends."""
    ends = [_series(p) for p in clean_list(text)] if re.search(SEPARATORS[0], text or "") else []
    series, at = _series(number)
    return len(ends) == 2 and ends[0][0] == ends[1][0] == series and ends[0][1] < at < ends[1][1]


def _series(number):
    """("INV2026", 17) for "INV-2026-17": what a numbering keeps, and what it counts."""
    found = re.fullmatch(r"(.*?)(\d*)", re.sub(r"[^A-Z0-9]+", " ", (number or "").upper()).strip())
    return found[1].replace(" ", ""), int(found[2] or -1)


def numbers_in(text: str) -> list[str]:
    """The words that could be invoice numbers, as a suggestion for the clerk."""
    return list(dict.fromkeys(w for w in _words(text) if re.search("[0-9]", w)))


def references_in(text: str) -> set[str]:
    """Every normalised reference that could be hidden in a text: up to five neighbouring pieces, at least one digit."""
    pieces = re.findall(r"[A-Z0-9]+", (text or "").upper())
    runs = {"".join(pieces[i:j]) for i in range(len(pieces)) for j in range(i + 1, min(i + 6, len(pieces) + 1))}
    return {r for r in runs if re.search("[0-9]", r)}


def stellar_address(text: str) -> str:
    """The address if it is a valid account (G...) or contract (C...) address, else ""."""
    text = (text or "").strip()
    valid = StrKey.is_valid_ed25519_public_key(text) or StrKey.is_valid_contract(text)
    return text if valid else ""


def _keyed_hash(salt: bytes, label: str, *fields: str) -> bytes:
    """HMAC-SHA256 with the company secret. Each field carries its length, so fields cannot run into each other."""
    body = b""
    for field in (label, *fields):
        raw = field.encode()
        body += len(raw).to_bytes(4, "big") + raw
    return hmac.new(salt, body, hashlib.sha256).digest()


def payment_key(salt: bytes, company: str, supplier: str, reference: str) -> bytes:
    """One invoice of one supplier. File number, line order, payment id and amount are left out on purpose."""
    ref = same_number(reference)
    if not ref:
        raise ValueError("a payment key needs an invoice reference")
    return _keyed_hash(salt, "key", company, supplier, ref)


def payee_hash(salt: bytes, company: str, supplier: str) -> bytes:
    return _keyed_hash(salt, "payee", company, supplier)
