"""Builds payment files and acts as the people who sign. Test keys are made on the spot and never stored."""

import base64
import hashlib
from contextlib import contextmanager
from decimal import Decimal
from xml.sax.saxutils import escape

from stellar_sdk import Keypair

from bankfile.ledger.merkle import code_message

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


def coded(service, code: Keypair, account, address) -> bytes:
    """What the supplier's page signs with the code in its link."""
    payee = bytes.fromhex(service.suppliers.get(account)["payee_hash"])
    return code.sign(code_message(service.ledger.address, payee, address))


@contextmanager
def approval_alone(service):
    """The approval is sent without the payment, and the payment has to wait, as when the server stops between them."""
    pay, service.signing.pay_soon, service.paying.next_lines = service.signing.pay_soon, lambda _: None, lambda _: []
    yield
    service.signing.pay_soon = pay
    del service.paying.next_lines


class People:
    """A preparer, two approvers with a wallet each, and a colleague who orders, on top of a service."""

    def __init__(self, service):
        self.service, self.keys, self.pages, self.codes = service, {}, {}, {}
        for name, role in (("ana", "preparer"), ("ben", "approver"), ("carla", "approver"), ("dora", "colleague")):
            self.add(name, role)

    def add(self, name, role="approver"):
        page = self.pages[name] = Keypair.random()
        key = self.keys[name] = Keypair.random() if role == "approver" else None
        self.service.store.run(
            "INSERT INTO users(name, role, password, address, page) VALUES(?,?,'x:x',?,?)",
            *(name, role, key and key.public_key, page.public_key),
        )
        return (key or page).public_key

    def user(self, name):
        return self.service.store.one("SELECT * FROM users WHERE name=?", name)

    def signs(self, name, purpose, subject=""):
        request = self.service.signing.begin(self.user(name), purpose, str(subject))
        page = {"payload": request["page_payload"]}
        by_page = sign(self.pages[name], page)
        signature = sign(self.keys[name], request) if self.keys[name] else by_page
        return self.service.signing.finish(self.user(name), request["id"], signature, by_page)

    def order(self, name="dora", supplier="Steel Ltd", amount="5000.00", contact="office@steel.example", first=True):
        """An order that `name` wrote down, before any bill came if it was the `first`."""
        order = self.service.orders.note(self.user(name), supplier, amount, contact)
        if first:
            self.service.store.run("UPDATE orders SET last_file=0 WHERE id=?", order)
        return order

    def sends_link(self, account, by="dora", order=None):
        """`by` says that the bill is for this order. Returns the token of the private page; `codes` has its code."""
        order, code = order or self.order(by), Keypair.random()
        public = code.raw_public_key().hex()
        self.signs(by, "vouch", f"{order}|{account}|{public}")
        token = self.service.orders.make_link(self.user(by), order, account)
        self.codes[token] = code
        return token

    def supplier_says(self, account, token, key, lost=False, old=None):
        """The supplier signs where to be paid, with `key`, and with the `old` wallet when there is one."""
        service, code = self.service, coded(self.service, self.codes[token], account, key.public_key)
        while True:
            request = service.supplier_page.next(token, key.public_key, code, lost)
            signer = key if request["address"] == key.public_key else old
            answer = service.supplier_page.signed(token, request["id"], signer.public_key, sign(signer, request))
            if answer[0] == "done":
                return answer[1]

    def enrol(self, account, by="carla", key=None):
        key = key or Keypair.random()
        order = self.order(by, contact=f"{account.lower()}@supplier.example")
        self.supplier_says(account, self.sends_link(account, by, order), key)
        return key

    def pay_file(self, data, approvers=("ben",), name="run.xml"):
        file_id = self.service.files.upload("ana", name, data)
        batch_id = self.service.batches.make("ana", file_id)
        for approver in approvers:
            self.signs(approver, "approve", batch_id)
        return file_id

    def lines(self, file_id):
        return self.service.store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number", file_id)

    def states(self, file_id):
        return [(line["state"], line["hold"]) for line in self.lines(file_id)]
