"""Builds payment files from two that accounting systems wrote for made-up suppliers: samples/with-invoice-numbers.xml and
samples/without-invoice-numbers.xml, where nobody had typed the numbers. When a case needs numbers in the second kind,
they are added in the place where the first kind has them."""

import copy
import itertools
import pathlib
import re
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


def real(kind):
    """The untouched file: "with" or "without" invoice numbers."""
    return (HERE / "samples" / f"{kind}-invoice-numbers.xml").read_bytes()


def make(lines, template="with", msgid=None, ctrlsum=None, count=None, inner_sum=None):
    """Same structure as the real file, with these lines. Amounts are copied as given."""
    root = ET.fromstring(real(template))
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
        tx.find(f"{Q}Cdtr/{Q}Nm").text = name.upper() if template == "with" and not line.name else name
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


def on_day(xml, days):
    """The same file, to be paid that many days from now."""
    day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + days * 86400))
    return re.sub(rb"[0-9-]{10}(?=</ReqdExctnDt>)", day.encode(), xml)
