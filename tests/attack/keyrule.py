"""Where rule 1's payment key goes wrong. Needs no server.

Compares three readings of "uppercase, letters and digits only":
  ascii    A to Z and 0 to 9 only
  unicode  any letter or digit, as written
  nfkc     any letter or digit, after Unicode normal form NFKC
"""
import re
import unicodedata

READINGS = {
    "ascii": lambda s: re.sub("[^A-Z0-9]", "", s.upper()),
    "unicode": lambda s: "".join(c for c in s.upper() if c.isalnum()),
    "nfkc": lambda s: "".join(c for c in unicodedata.normalize("NFKC", s).upper() if c.isalnum()),
}
S, S2 = "supplier-1", "supplier-2"
DIFFERENT, SAME = "different", "same"
PAIRS = [   # what they really are, (supplier, text), (supplier, text), why
    (DIFFERENT, (S, "2026-1/12"), (S, "2026-11/2"), "separator carried meaning"),
    (DIFFERENT, (S, "1.10"), (S, "11.0"), "separator carried meaning"),
    (DIFFERENT, (S, "17"), (S, "17"), "numbering starts again each year; no date in the key"),
    (DIFFERENT, (S, "\u0391-120"), (S, "\u0392-120"), "Greek series alpha and beta"),
    (DIFFERENT, (S, "\u0421\u0447\u0451\u0442 12"), (S, "\u0410\u043a\u0442 12"), "Cyrillic words only"),
    (DIFFERENT, ("shared account", "INV-7"), ("shared account", "INV-7"), "two suppliers, one bank account"),
    (SAME, (S, "SI2612-0002 - BOLT88"), (S, "SI2612-0009 - BOLT88"), "typed twice in Dolibarr, whose own number leads"),
    (SAME, (S, "SI2612-0002 - BOLT88"), (S, "BOLT/88"), "Dolibarr, then Tryton"),
    (SAME, (S, "88"), (S, "0088"), "leading zeros"),
    (SAME, (S, "BOLT/88"), (S, "Invoice BOLT/88"), "a word in front"),
    (SAME, (S, "BOLT/88"), (S, "B0LT/88"), "zero typed for O"),
    (SAME, (S, "BOLT/88 + BOLT/89"), (S, "BOLT/89 + BOLT/88"), "joint payment, other order"),
    (SAME, (S, "BOLT/88 + BOLT/89"), (S, "BOLT/88"), "joint payment, then alone"),
    (SAME, (S, "CAF\u00c9-88"), (S, "CAFE\u0301-88"), "accent stored in two ways"),
    (SAME, (S, "CAF\u00c9-88"), (S, "CAFE-88"), "accent left out"),
    (SAME, (S, "\uff22\uff2f\uff2c\uff34\uff18\uff18"), (S, "BOLT88"), "full-width letters"),
    (SAME, (S, "BOLT/88"), (S2, "BOLT/88"), "supplier moved to another bank account"),
]


def verdict(kind, same_key):
    if kind == SAME:
        return "ok" if same_key else "PAYS TWICE"
    return "BLOCKED" if same_key else "ok"


if __name__ == "__main__":
    print(f"{'really':10}{'first':26}{'second':26}" + "".join(f"{r:12}" for r in READINGS) + "why")
    for kind, (s1, a), (s2, b), why in PAIRS:
        cells = [verdict(kind, (s1, f(a)) == (s2, f(b))) for f in READINGS.values()]
        print(f"{kind:10}{a:26}{b:26}" + "".join(f"{c:12}" for c in cells) + why)
