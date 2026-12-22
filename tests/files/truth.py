"""A second reader, written only for this test. It shares no code with the server and does not care about versions.
It lists what a payment file says, line by line, so the server's reading can be compared with it."""

import re
import xml.etree.ElementTree as ET
from decimal import Decimal


def _local(e):
    return e.tag.rsplit("}", 1)[-1]


def _kids(node, path):
    nodes = [node]
    for name in path.split("/"):
        nodes = [c for n in nodes for c in n if _local(c) == name]
    return nodes


def _one(node, path):
    found = _kids(node, path)
    return " ".join((found[0].text or "").split()) if found else ""


def _account(node, path):
    return _one(node, path + "/Id/IBAN").replace(" ", "") or _one(node, path + "/Id/Othr/Id")


def iban_fits(text):
    if not re.fullmatch("[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", text):
        return False
    turned = text[4:] + text[:4]
    return int("".join(str(ord(c) - 55) if c.isalpha() else c for c in turned)) % 97 == 1


def read(data):
    root = ET.fromstring(data)
    space = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""
    top = root[0]
    head = _kids(top, "GrpHdr")[0]
    lines, debtors = [], set()
    for block in _kids(top, "PmtInf"):
        debtors.add(_account(block, "DbtrAcct"))
        for tx in _kids(block, "CdtTrfTxInf"):
            amounts = _kids(tx, "Amt/InstdAmt")
            other = _kids(tx, "Amt/EqvtAmt/Amt")
            iban = _one(tx, "CdtrAcct/Id/IBAN").replace(" ", "")
            lines.append(
                {
                    "amount": (amounts[0].text or "").strip() if amounts else "",
                    "currency": amounts[0].get("Ccy", "") if amounts else "",
                    "other_amount": (other[0].text or "").strip() if other else "",
                    "name": _one(tx, "Cdtr/Nm"),
                    "account": _account(tx, "CdtrAcct"),
                    "iban": iban,
                    "end_to_end_id": _one(tx, "PmtId/EndToEndId"),
                    "method": _one(block, "PmtMtd"),
                    "block": _one(block, "PmtInfId"),
                    "invoices": [_one(d, "Nb") for d in _kids(tx, "RmtInf/Strd/RfrdDocInf") if _one(d, "Nb")],
                    "creditor_refs": [_one(d, "Ref") for d in _kids(tx, "RmtInf/Strd/CdtrRefInf") if _one(d, "Ref")],
                    "free_text": " ".join(" ".join((u.text or "").split()) for u in _kids(tx, "RmtInf/Ustrd")),
                }
            )
    total = sum((Decimal(l["amount"] or l["other_amount"] or "0") for l in lines), Decimal(0))
    return {
        "space": space,
        "says_count": _one(head, "NbOfTxs"),
        "says_total": _one(head, "CtrlSum"),
        "count": len(lines),
        "total": total,
        "debtors": debtors,
        "lines": lines,
    }


def reference(line):
    """What a person would call the invoice reference: a document number, else a creditor reference, else free text."""
    return " + ".join(dict.fromkeys(line["invoices"] or line["creditor_refs"])) or line["free_text"]
