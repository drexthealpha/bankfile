"""The steps of the demo that need no signature: the file, the customer, the small bill and the statement."""

from __future__ import annotations

import base64
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flask import request

from ..core import DAY, Problem, ask_ledger
from .next_company import NextCompany

if TYPE_CHECKING:
    from ..service import Service

HERE = Path(__file__).resolve().parent
WITHOUT_NETWORK = f"To see the same screens without the network: sh {HERE.parents[1] / 'start.sh'} practice"
FILES = ("bank-file-1.xml", "bank-file-2.xml", "bank-file-small.xml")
CUSTOMER_REFERENCE, CUSTOMER_AMOUNT = "RF88 2026 0042", "1480.00"  # as printed on invoice 2026-0042


def sample(name: str, practice: bool) -> bytes:
    """The file as the accounting system made it. The last two bills of the first are due in 60 days, the small one
    in a minute: enough for three signatures. Without a network they need no time."""
    later = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 60 * DAY)).encode()
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + (3 if practice else 75))).encode()
    file = (HERE / name).read_bytes().replace(b"2027-05-31", later)
    return file.replace(b"2026-12-14T10:01:00Z", soon)


def steps(service: Service, person: Callable[[str], Any], pages: str) -> dict[str, Callable[[], dict]]:
    """Each step by its name in the address."""
    store = service.store
    ledger: Any = service.ledger
    ore: dict[str, Any] = {}  # Ore Ltd, with a contract of its own, and what its supplier was asked to sign

    def open_account() -> dict:
        try:
            service.people.open_account("ben")
        except Problem as problem:
            raise Problem(f"{problem} {WITHOUT_NETWORK}") from problem
        return {}

    def upload() -> dict:
        name = FILES[int(request.get_json()["file"]) - 1]
        file_id = service.files.upload("ana", name, sample(name, ledger.practice))
        service.batches.send_ready(file_id)
        return {"file": file_id}

    def customer_pays() -> dict:
        """The customer is played here. Everything after the payment is the server's normal work."""
        reference, cents, address = service.receiving.payment_request(CUSTOMER_REFERENCE, CUSTOMER_AMOUNT)
        with service.shared.one_at_a_time:
            tx = ask_ledger(ledger.play_customer, cents, address, service.paying.with_customer(cents))
            locked = service.paying.lock_parts()
        return {
            "tx": ledger.explorer(tx),
            "locked": [ledger.explorer(tx) for tx in locked],
            "address": address,
            "page": f"{pages}/#/pay?reference={reference}&amount={CUSTOMER_AMOUNT}",
        }

    def small_bill() -> dict:
        """Tried again under a new number when somebody was too slow to sign before its day."""
        tried = store.one("SELECT COUNT(*) AS n FROM files WHERE filename=?", FILES[2])["n"]
        file = sample(FILES[2], ledger.practice).replace(b"RUN-SMALL", b"RUN-SMALL-%d" % tried)
        file_id = service.files.upload("ana", FILES[2], file.replace(b"/0511", b"/%04d" % (511 + tried)))
        if tried:  # it looks like a repeat of the first one: an approver says that it is not, as on the normal pages
            for line in store.all("SELECT id FROM lines WHERE file_id=? AND hold='doubt'", file_id):
                service.releasing.clear_doubt(person("ben"), line["id"], "The first try was not signed in time.")
        service.batches.send_ready(file_id)
        return {"file": file_id}

    def ore_opens() -> dict:
        """Ore Ltd makes its own contract. Its supplier says there where it is paid."""
        supplier = str(request.get_json()["supplier"])
        with service.shared.one_at_a_time:
            ore["company"] = company = NextCompany(ledger)
            contract = ask_ledger(company.open)
            ore["asked"] = asked = ask_ledger(company.ask, supplier)
        payload = base64.b64encode(ledger.payload(asked, supplier)).decode()
        return {
            "contract": contract,
            "request": {"payload": payload},
            "tx": ledger.explorer_site + "/contract/" + contract,
        }

    def ore_approves() -> dict:
        """The supplier signed. Ore Ltd approves its bill of 40.00, and tells our server that it follows the small bill."""
        said = request.get_json()
        company, supplier = ore.get("company"), str(said["supplier"])
        if not company:
            raise Problem("The program was started again in the meantime. Press the button once more.")
        line = store.one("SELECT * FROM lines WHERE key=? ORDER BY id DESC", str(said["key"]))
        due = service.batches.lines(line["batch_id"])[line["id"]].due
        with service.shared.one_at_a_time:
            ask_ledger(company.linked, ore["asked"], supplier, base64.b64decode(said["signature"]))
            follows = ask_ledger(company.approve, supplier, 40_00, due)
        return follows | {"tx": ledger.explorer(follows["tx"])}

    def small_bill_paid() -> dict:
        """What each company got from the small bill. The server's own worker pays it when its hour comes."""
        service.signing.pay_soon(None)
        line = store.one(
            "SELECT l.* FROM lines l JOIN files f ON f.id=l.file_id WHERE f.filename=? ORDER BY l.id DESC", FILES[2]
        )
        parts = service.batches.passed_on(line["id"])
        return {
            "paid": line["state"] == "paid",
            "key": line["key"],
            "parts": [part | {"tx": ledger.explorer(part["tx"])} for part in parts],
            "next": ledger.explorer(ask_ledger(ore["company"].paid_in)) if ore and line["state"] == "paid" else "",
        }

    def statement() -> dict:
        number = service.books.make_statement("ana")
        row = store.one("SELECT * FROM statements WHERE id=?", number)
        return {"opening": row["opening"], "closing": row["closing"], "file": f"/api/statements/{number}.xml"}

    return {
        "open": open_account,
        "upload": upload,
        "small-bill": small_bill,
        "small-bill-paid": small_bill_paid,
        "ore-opens": ore_opens,
        "ore-approves": ore_approves,
        "customer-pays": customer_pays,
        "statement": statement,
    }
