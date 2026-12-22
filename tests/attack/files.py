"""Builds payment files from two real ones: samples/dolibarr.xml and samples/tryton-noref.xml.

The Tryton sample has no invoice references (none were typed). When a case needs
them, they are added to it in the place Dolibarr uses, so those files are derived.
"""
import copy
import itertools
import pathlib
import time
import xml.etree.ElementTree as ET
from collections import namedtuple
from decimal import Decimal

HERE = pathlib.Path(__file__).parent
NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"
Q = "{" + NS + "}"
STEEL, BOLT, UNKNOWN = "DE89370400440532013000", "FR1420041010050500013M02606", "BE85735556927306"
NAMES = {STEEL: "Steel Ltd", BOLT: "Bolt SA", UNKNOWN: "Unknown BV"}
Line = namedtuple("Line", "iban amount ref ccy name e2e", defaults=("EUR", None, None))
ET.register_namespace("", NS)
_count = itertools.count(1)
_run = str(int(time.time()))[-6:]


def fresh():
    """A number no earlier case or run has used."""
    return f"{_run}{next(_count):03d}"


def real(system):
    return (HERE / "samples" / {"dolibarr": "dolibarr.xml", "tryton": "tryton-noref.xml"}[system]).read_bytes()


def make(lines, system="dolibarr", msgid=None, ctrlsum=None, count=None, inner_sum=None):
    """Same structure as the real file, with these lines. Amounts are copied as given."""
    root = ET.fromstring(real(system))
    init = root[0]
    head, block = init.find(Q + "GrpHdr"), init.find(Q + "PmtInf")
    old = block.findall(Q + "CdtTrfTxInf")
    for x in old:
        block.remove(x)
    number = msgid or "T1/" + fresh()
    head.find(Q + "MsgId").text = number
    block.find(Q + "PmtInfId").text = number + "-1"
    for i, line in enumerate(lines, 1):
        tx = copy.deepcopy(old[0])
        e2e = line.e2e or f"P{fresh()}-{i}"
        for tag in ("InstrId", "EndToEndId"):
            for node in tx.iter(Q + tag):
                node.text = e2e
        amt = tx.find(f"{Q}Amt/{Q}InstdAmt")
        amt.text, amt.attrib["Ccy"] = str(line.amount), line.ccy
        name = line.name or NAMES.get(line.iban, "Somebody")
        tx.find(f"{Q}Cdtr/{Q}Nm").text = name.upper() if system == "dolibarr" and not line.name else name
        tx.find(f"{Q}CdtrAcct/{Q}Id/{Q}IBAN").text = line.iban
        info = tx.find(Q + "RmtInf")
        if info is not None:
            tx.remove(info)
        if line.ref is not None:
            ET.SubElement(ET.SubElement(tx, Q + "RmtInf"), Q + "Ustrd").text = line.ref
        block.append(tx)
    try:
        total = str(sum((Decimal(str(x.amount)) for x in lines), Decimal(0)))
    except ArithmeticError:
        total = "0"
    head.find(Q + "CtrlSum").text = ctrlsum or total
    block.find(Q + "CtrlSum").text = inner_sum or ctrlsum or total
    for part in (head, block):
        part.find(Q + "NbOfTxs").text = str(count or len(lines))
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root)
