"""Builds payment files and acts as the people who sign. Test keys are made on the spot and never stored."""

import base64
import hashlib
from decimal import Decimal
from xml.sax.saxutils import escape

from stellar_sdk import Keypair

OWN = "NL91ABNA0417164300"
STEEL, BOLT, OTHER = "DE89370400440532013000", "FR1420041010050500013M02606", "BE68539007547034"


def pain(rows, msg="M1", version="03", count=None, total=None, own=OWN, date="2026-01-02", head=""):
    """rows: (iban, name, amount, reference) with optional currency."""
    lines = ""
    for n, row in enumerate(rows, 1):
        iban, name, amount, reference, currency = (*row, "EUR")[:5]
        remittance = f"<RmtInf><Ustrd>{escape(reference)}</Ustrd></RmtInf>" if reference else ""
        lines += (
            f'<CdtTrfTxInf><PmtId><EndToEndId>{msg}-{n}</EndToEndId></PmtId><Amt><InstdAmt Ccy="{currency}">{amount}</InstdAmt></Amt>'
            f"<Cdtr><Nm>{escape(name)}</Nm></Cdtr><CdtrAcct><Id><IBAN>{iban}</IBAN></Id></CdtrAcct>{remittance}</CdtTrfTxInf>"
        )
    count = len(rows) if count is None else count
    total = sum(Decimal(r[2]) for r in rows) if total is None else total
    bic = "BIC" if version == "03" else "BICFI"
    day = date if int(version) < 8 else f"<Dt>{date}</Dt>"
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{head}<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.001.001.{version}"><CstmrCdtTrfInitn>'
        f"<GrpHdr><MsgId>{msg}</MsgId><CreDtTm>2026-01-02T10:00:00</CreDtTm><NbOfTxs>{count}</NbOfTxs><CtrlSum>{total}</CtrlSum><InitgPty><Nm>Us</Nm></InitgPty></GrpHdr>"
        f"<PmtInf><PmtInfId>P-{msg}</PmtInfId><PmtMtd>TRF</PmtMtd><ReqdExctnDt>{day}</ReqdExctnDt><Dbtr><Nm>Us</Nm></Dbtr><DbtrAcct><Id><IBAN>{own}</IBAN></Id></DbtrAcct>"
        f"<DbtrAgt><FinInstnId><{bic}>ABNANL2A</{bic}></FinInstnId></DbtrAgt>{lines}</PmtInf></CstmrCdtTrfInitn></Document>"
    ).encode()


def sign(key: Keypair, request: dict) -> bytes:
    """What the browser does: sign sha256 of the payload."""
    return key.sign(hashlib.sha256(base64.b64decode(request["payload"])).digest())


class People:
    """A preparer and two approvers with their own keys, on top of a service."""

    def __init__(self, service):
        self.service, self.keys = service, {}
        for name, role in (("ana", "preparer"), ("ben", "approver"), ("carla", "approver")):
            self.add(name, role)

    def add(self, name, role="approver"):
        key = self.keys[name] = Keypair.random() if role == "approver" else None
        self.service.store.run(
            "INSERT INTO users(name, role, password, address) VALUES(?,?,'x:x',?)", name, role, key and key.public_key
        )
        return key and key.public_key

    def user(self, name):
        return self.service.store.one("SELECT * FROM users WHERE name=?", name)

    def signs(self, name, purpose, subject=""):
        request = self.service.begin(self.user(name), purpose, str(subject))
        return self.service.finish(self.user(name), request["id"], sign(self.keys[name], request))

    def enrol(self, supplier_id, approver="carla", key=None, confirm=True):
        key = key or Keypair.random()
        token = self.service.invite(self.user(approver), supplier_id)
        while True:
            request = self.service.supplier_next(token, key.public_key)
            if self.service.supplier_signed(token, request["id"], key.public_key, sign(key, request))[0] == "done":
                break
        if confirm:
            self.signs(approver, "link", supplier_id)
        return key

    def pay_file(self, data, approvers=("ben",), name="run.xml"):
        file_id = self.service.upload("ana", name, data)
        batch_id = self.service.make_batch("ana", file_id)
        for approver in approvers:
            self.signs(approver, "approve", batch_id)
        return file_id

    def lines(self, file_id):
        return self.service.store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number", file_id)

    def states(self, file_id):
        return [(line["state"], line["hold"]) for line in self.lines(file_id)]
