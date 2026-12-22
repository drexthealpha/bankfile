"""The payment core: files, lines, batches, approvals, payments, statements.

Two rules hold everywhere. A line is written down before anything is sent. What was paid is read from the ledger,
never from our own records."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

import readers
from readers import table, table_writer
from . import rules, statement
from .ledger import LedgerDown, LedgerRefused, PayLine, Prepared
from .store import now

LINES_PER_PAYMENT = 25  # measured on testnet: 33 lines fit with one invoice each, 31 with two, 9 with twenty
KEYS_PER_PAYMENT = 60
APPROVAL_DAYS = 7
INVITE_DAYS = 7
SAME_AMOUNT_DAYS = 90
SIGNING_SECONDS = 15 * 60
DAY = 86400
# Errors that concern the whole batch, not one line. Trying the lines one by one would not help.
BATCH_ERRORS = {"Paused", "BatchNotFound", "BatchExpired", "BatchCancelled", "SecondApprovalNeeded"}


class Problem(ValueError):
    """Something the person can understand and act on."""


@dataclass(frozen=True)
class Company:
    id: str
    name: str
    account: str
    currency: str
    limit_cents: int
    salt: bytes


class Service:
    def __init__(self, store, ledger, company, wait_seconds=60):
        self.store, self.ledger, self.company = store, ledger, company
        self.wait_seconds = wait_seconds  # how long to wait for the ledger to confirm
        self.pay_soon = self.pay  # the running server replaces this with its background worker
        self.sending = threading.RLock()  # one sender at a time: the sending account has one sequence number

    # ---- Opening the account ----

    def approvers(self):
        return self.store.all("SELECT * FROM users WHERE role='approver' AND address IS NOT NULL ORDER BY id")

    def open_account(self, who):
        addresses = [a["address"] for a in self.approvers()]
        if len(addresses) < 2:
            raise Problem("Two approvers must first make their approval key.")
        with self.sending:
            self._ledger(self.ledger.open_account, addresses, self.company.limit_cents)
        self.store.note(who, "opened the company account")

    @staticmethod
    def _ledger(call, *args, **kwargs):
        """Turn ledger errors into messages for people."""
        try:
            return call(*args, **kwargs)
        except LedgerRefused as e:
            raise Problem(f"The ledger refused: {e}") from e
        except LedgerDown as e:
            raise Problem(f"The ledger cannot be reached now. Nothing was changed. {e}") from e

    # ---- Files ----

    def upload(self, who, filename, data):
        """Store a file and judge every line. Nothing is paid here."""
        if not self._ledger(self.ledger.is_open):
            raise Problem("Open the company account first.")
        filename = os.path.basename(filename.replace("\\", "/"))[:100] or "file"
        digest = hashlib.sha256(data).hexdigest()
        with self.store.change() as db:
            for same in self.store.all("SELECT * FROM files WHERE digest=? ORDER BY id DESC", digest):
                if self.store.one("SELECT 1 FROM lines WHERE file_id=? AND state IN ('batched','sending','paid')", same["id"]):
                    raise Problem(f"This exact file was already uploaded on {same['uploaded_at'][:10]}, as file {same['id']}, "
                                  "and payments from it were made or are waiting.")
                if same["state"] == "columns":
                    return same["id"]
            file_id = db.execute("INSERT INTO files(digest, filename, msg_id, version, state, raw, uploaded_by, uploaded_at)"
                                 " VALUES(?,?,'','','columns',?,?,?)", (digest, filename, data, who, now())).lastrowid
            # Nothing was paid from an earlier copy, so the new copy takes its place.
            db.execute("UPDATE lines SET state='refused', hold=NULL, code='AM05', reason=? WHERE state IN ('ready','held')"
                       " AND file_id IN (SELECT id FROM files WHERE digest=? AND id<>?)",
                       (f"Uploaded again as file {file_id}.", digest, file_id))
        self._read_file(who, file_id)
        return file_id

    def _read_file(self, who, file_id, mapping=None):
        """Read a stored file into lines. A table whose columns nobody confirmed yet stays in the state 'columns'."""
        file = self.store.one("SELECT * FROM files WHERE id=?", file_id)
        data, filename = file["raw"], file["filename"]
        try:
            reader = readers.reader_for(data, filename)
            options = {}
            if reader is table:
                mapping = mapping or table.recall(self.store, data)
                options["mapping"] = mapping
            parsed = reader.read(data, filename, self.company.currency, **options)
            others = {rules.normal_account(a) for a in parsed.debtor_accounts} - {self.company.account}
            if others:
                raise readers.BadFile("The file pays from another account than this company's account.", "AC01",
                                      parsed.msg_id, parsed.version)
        except table.NeedsMapping as e:
            self.store.run("UPDATE files SET version=? WHERE id=?", e.version, file_id)
            self.store.note(who, f"uploaded file {file_id}, waiting for its columns to be confirmed")
            return
        except readers.BadFile as e:
            self.store.run("UPDATE files SET state='refused', msg_id=?, version=?, code=?, reason=? WHERE id=?",
                           e.msg_id, e.version, e.code, e.reason, file_id)
            self.store.note(who, f"uploaded file {file_id}, refused: {e.reason}")
            return
        with self.store.change() as db:
            if self.store.one("SELECT state FROM files WHERE id=?", file_id)["state"] != "columns":
                raise Problem("The columns of this file were already confirmed.")
            db.execute("UPDATE files SET state='open', msg_id=?, version=?, notes=?, mapping=? WHERE id=?",
                       (parsed.msg_id or f"FILE-{file_id}", parsed.version, json.dumps(parsed.notes),
                        json.dumps(asdict(mapping)) if mapping else None, file_id))
            for line in parsed.lines:
                self._insert_line(db, file_id, line)
            self.store.note(who, f"uploaded file {file_id} with {len(parsed.lines)} lines")
        self.check_lines(file_id)

    def confirm_columns(self, who, file_id, columns, header_row, answers):
        """The clerk says what the columns mean. Kept for later files with the same header row.
        Raises table.NeedsMapping, with what is still open, when an answer is missing."""
        file = self.store.one("SELECT * FROM files WHERE id=? AND state='columns'", file_id)
        if not file:
            raise Problem("This file does not wait for its columns.")
        try:
            mapping = table.confirm(file["raw"], columns, who, header_row, **answers)
        except table.NeedsMapping:
            raise
        except ValueError as e:
            raise Problem(f"These answers do not fit the file: {e}.") from e
        self._read_file(who, file_id, mapping)
        table.remember(self.store, mapping)
        self.store.note(who, f"confirmed the columns of file {file_id}")

    def choose_columns_again(self, who, file_id):
        """The columns were wrong. Possible until a line of the file is in a batch."""
        with self.store.change() as db:
            used = self.store.one("SELECT 1 FROM lines WHERE file_id=? AND (state IN ('batched','sending','paid') OR id IN"
                                  " (SELECT line_id FROM batch_lines))", file_id)
            if used or not self.store.one("SELECT 1 FROM files WHERE id=? AND state='open' AND mapping IS NOT NULL", file_id):
                raise Problem("The columns of this file can no longer be changed.")
            db.execute("DELETE FROM lines WHERE file_id=?", (file_id,))
            db.execute("UPDATE files SET state='columns', mapping=NULL WHERE id=?", (file_id,))
            self.store.note(who, f"wants to choose the columns of file {file_id} again")

    def table_with_results(self, file_id):
        """(file name, the uploaded table with Status, Date and Receipt added). Everything else in it stays as it was."""
        file = self.store.one("SELECT * FROM files WHERE id=? AND mapping IS NOT NULL", file_id)
        if not file:
            raise Problem("Only a CSV or Excel file can be given back with results.")
        rows = {}
        for line in self.store.all("SELECT l.*, m.at FROM lines l LEFT JOIN movements m ON m.line_id=l.id WHERE l.file_id=?"
                                   " ORDER BY l.number, l.part", file_id):
            rows.setdefault(line["number"], []).append(line)
        results = {number: self._table_result(parts) for number, parts in rows.items()}
        try:
            return file["filename"], table_writer.write(file["raw"], table.Mapping(**json.loads(file["mapping"])), results)
        except readers.BadFile as e:
            raise Problem(e.reason) from e

    @staticmethod
    def _table_result(parts):
        words = {"ready": "Ready", "held": "Held", "refused": "Refused", "batched": "Waiting for approval", "sending": "Being paid"}
        paid = [p for p in parts if p["state"] == "paid"]
        texts = ["Paid"] if len(paid) == len(parts) else [
            ("Paid " + p["reference"]) if p["state"] == "paid" else f"{words[p['state']]}. {p['reason']}".strip() for p in parts]
        return table_writer.Result("; ".join(texts), max((p["at"][:10] for p in paid), default=""), " ".join(dict.fromkeys(p["tx"] for p in paid)))

    def _insert_line(self, db, file_id, line):
        account, cents = rules.normal_account(line.supplier_id), rules.to_cents(line.amount_text)
        problem = line.problem or self._line_problem(line, account, cents)
        code, reason = problem or ("", "")
        db.execute(
            "INSERT INTO lines(file_id, number, payment_info_id, instruction_id, end_to_end_id, name, account,"
            " account_is_iban, amount_text, cents, currency, reference, original_text, remittance, shape, date,"
            " state, code, reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (file_id, line.row, line.payment_info_id, line.instruction_id, line.end_to_end_id, line.name, account,
             line.supplier_is_iban, line.amount_text, cents, line.currency, line.reference, line.reference,
             json.dumps(line.remittance), self._shape(line), line.date, "refused" if problem else "held", code, reason))

    @staticmethod
    def _shape(line):
        """Whether the line names exactly one invoice. Only then may it get a payment key without a person."""
        shape = rules.looks_like(line.reference)
        if rules.clean_list(line.reference):
            return "list"
        if line.many_invoices:
            return "many"
        if line.structured and shape != "none":  # its own field, so spaces or missing digits are no doubt
            return "many" if set(line.reference) & set(",;+&|") else "one"
        return shape

    def _line_problem(self, line, account, cents):
        """Why a line can never be paid as written, as (ISO code, plain reason)."""
        if line.currency != self.company.currency:
            return "AM03", f"The currency is {line.currency or 'missing'}. This account pays only {self.company.currency}."
        if cents is None:
            return "AM12", f"The amount {line.amount_text or '(empty)'} is not a plain amount with at most two decimals."
        if cents == 0:
            return "AM01", "The amount is zero."
        if not account:
            return "AC01", "The supplier's account number is missing."
        if line.supplier_is_iban and not rules.iban_ok(account):
            return "AC01", "The supplier's IBAN is wrong: its check digits do not fit."
        return None

    # ---- Judging lines ----

    def check_lines(self, file_id=None):
        """Judge every open line again against our records and the ledger. Safe to call at any time."""
        where, args = ("AND file_id=?", (file_id,)) if file_id else ("", ())
        lines = self.store.all(f"SELECT * FROM lines WHERE state IN ('ready','held') {where} ORDER BY id", *args)
        prepared = []
        for line in lines:
            supplier = self._supplier_of(line["account"], line["name"])
            pieces = {"one": [line["reference"]], "list": rules.clean_list(line["reference"])}.get(line["shape"], [])
            keys = {self._key(supplier, p): p for p in pieces}
            hidden = {self._key(supplier, r): r for r in self._hidden_in(line)}
            prepared.append((line, supplier, keys, hidden))
        asked = {k for _, _, keys, hidden in prepared for k in (*keys, *hidden)}
        paid = self._ledger(self.ledger.paid_many, asked)
        linked = self._ledger(self.ledger.payee_many, {bytes.fromhex(s["payee_hash"]) for _, s, _, _ in prepared})
        today = now()[:10]
        with self.store.change():
            for line, supplier, keys, hidden in prepared:
                address = linked[bytes.fromhex(supplier["payee_hash"])]
                if address and (supplier["address"], supplier["state"]) != (address, "linked"):
                    self.store.run("UPDATE suppliers SET address=?, state='linked' WHERE id=?", address, supplier["id"])
                inside = [r for k, r in hidden.items() if k not in keys and paid[k].count]
                self._judge(line, supplier, keys, {k: paid[k] for k in keys}, address, today, inside)

    def _key(self, supplier, reference):
        return rules.payment_key(self.company.salt, self.company.id, supplier["id"], reference)

    def _judge(self, line, supplier, keys, paid, address, today, inside):
        """`keys` maps each payment key of the line to the invoice number it stands for, `paid` to the ledger's record."""
        fresh = self.store.one("SELECT * FROM lines WHERE id=?", line["id"])
        if fresh["state"] not in ("ready", "held") or (fresh["reference"], fresh["cents"]) != (line["reference"], line["cents"]):
            return  # changed while we asked the ledger
        names = [k.hex() for k in keys]
        self.store.run("DELETE FROM line_keys WHERE line_id=?", line["id"])
        self.store.db.executemany("INSERT INTO line_keys VALUES(?,?)", [(line["id"], k) for k in names])
        if keys and self._recover_lost_record(line, supplier, paid):
            return
        code, kind, reason = self._hold(line, supplier, keys, paid, address, today, inside) or ("", None, "")
        seq = next(iter(paid.values())).last_seq + 1 if len(paid) == 1 else 1
        self.store.run("UPDATE lines SET state=?, code=?, hold=?, reason=?, warning=?, supplier_id=?, key=?, keys=?, seq=? WHERE id=?",
                       "held" if kind else "ready", code, kind, reason, self._warning(line, supplier),
                       supplier["id"], names[0] if names else None, json.dumps(names), seq, line["id"])

    def _hold(self, line, supplier, keys, paid, address, today, inside):
        """Why a line must wait, as (ISO code, kind, plain reason), or None when it is ready."""
        if line["shape"] == "none":
            return "NARR", "reference", "There is no invoice reference. Type it in to release this line."
        doubts = self._doubts(line, supplier, inside)
        known = " " + next(iter(doubts.values())) if doubts else ""
        if line["shape"] == "many":
            return "NARR", "many", ("The text may name more than one invoice. Split the line, one part for each invoice, "
                                    "or type the number if it is only one." + known)
        if line["shape"] == "unclear":
            return "NARR", "unclear", "The text is not exactly one invoice number. Type the number, or split the line." + known
        for key, name in keys.items():
            rival = self.store.one(
                "SELECT l.* FROM lines l JOIN line_keys k ON k.line_id=l.id WHERE k.key=? AND l.id<>?"
                " AND (l.state IN ('batched','sending') OR (l.state='ready' AND l.id<?)) ORDER BY l.id LIMIT 1",
                key.hex(), line["id"], line["id"])
            if rival:
                return "AM05", "busy", (f"Invoice {name} is already waiting in file {rival['file_id']}, line "
                                        f"{rival['number']}. Finish or reject that line first.")
        used = [f"{name} was already paid {self._times(paid[key])}" for key, name in keys.items() if paid[key].count]
        if used and len(keys) > 1:
            return "AM05", "many", (f"This line pays {len(keys)} invoices, but {' and '.join(used)}. "
                                    "Split the line, one part for each invoice, then reject the part that was paid.")
        if used and not self._repeat_allowed(line, *paid.items()):
            return "AM05", "repeat", (f"This invoice was already paid {self._times(next(iter(paid.values())))}. "
                                      "Paying it again needs an approver.")
        if doubts:
            return "AM05", "doubt", next(iter(doubts.values())) + " An approver can release it with a reason."
        if not address:
            return "AC01", "supplier", "This supplier has no linked Stellar address yet."
        if line["hold"] == "ledger" and line["reason"]:
            return "NARR", "ledger", line["reason"]
        if line["date"] > today:
            return "DT01", "date", f"The file asks to pay on {line['date']}. The line becomes ready on that day."
        return None

    @staticmethod
    def _times(paid):
        times = "once" if paid.count == 1 else f"{paid.count} times"
        shared = f" together with {paid.joined - 1} other" if paid.joined > 1 else ""
        return f"{times}{shared}, {rules.money(paid.total)} in total"

    @staticmethod
    def _repeat_allowed(line, item):
        key, paid = item
        return line["repeat_by"] and line["key"] == key.hex() and line["seq"] == paid.last_seq + 1

    @staticmethod
    def _own_references(line):
        """The normalised invoice numbers for which this line gets payment keys."""
        if line["shape"] == "list":
            return {rules.normal_reference(p) for p in rules.clean_list(line["reference"])}
        return {rules.normal_reference(line["reference"])} if line["shape"] == "one" else set()

    @staticmethod
    def _hidden_in(line):
        """References in the line's text. When a person typed the number, the file's own text still counts; when the line
        was split, each part answers only for its own number."""
        text = line["reference"] if line["part"] else f"{line['original_text']} | {line['reference']}"
        return rules.references_in(text)

    def _doubts(self, line, supplier, hidden_paid):
        """What makes this line look like an earlier payment to the supplier under another reference.
        {who or what it resembles: plain reason}. The same reference is not meant here: that is the same key."""
        doubts = {f"ledger:{r}": f"This text contains {r}, which was already paid to this supplier." for r in hidden_paid}
        own, hidden = self._own_references(line), self._hidden_in(line)
        since = (datetime.now(timezone.utc) - timedelta(days=SAME_AMOUNT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
        expected = self.store.one("SELECT 1 FROM expected WHERE supplier_id=? AND cents=?", supplier["id"], line["cents"])
        others = self.store.all(
            "SELECT l.*, m.at FROM lines l LEFT JOIN movements m ON m.line_id=l.id WHERE l.supplier_id=?"
            " AND NOT (l.file_id=? AND l.number=?)"
            " AND (l.state IN ('paid','batched','sending') OR (l.state='ready' AND l.id<?)) ORDER BY l.id DESC",
            supplier["id"], line["file_id"], line["number"], line["id"])
        for other in others:
            name, theirs = other["reference"], self._own_references(other)
            when = f"paid {other['at'][:10]}" if other["at"] else "not paid yet"
            if theirs & own:
                continue  # the same key; the ledger's record decides
            if theirs & hidden or own & rules.references_in(other["original_text"]):
                for shared in theirs & hidden:
                    doubts.pop(f"ledger:{shared}", None)
                doubts[f"line:{other['id']}"] = f"This text and the payment {name}, {when}, name the same number."
            elif (own and other["cents"] == line["cents"] and not expected and other["state"] != "ready"
                  and (not other["at"] or other["at"].replace(" ", "T") >= since)):
                doubts[f"line:{other['id']}"] = f"Possible repeat of {name}, {when}. The supplier and the amount are the same."
        return {k: v for k, v in doubts.items() if k not in json.loads(line["cleared"])}

    def _warning(self, line, supplier):
        """A remark that does not stop payment: two lines ready together with the same supplier and amount."""
        twin = self.store.one("SELECT * FROM lines WHERE supplier_id=? AND cents=? AND reference<>? AND id<>? AND state='ready'"
                              " ORDER BY id DESC LIMIT 1", supplier["id"], line["cents"], line["reference"], line["id"])
        return twin and f"Same supplier and amount as file {twin['file_id']}, line {twin['number']} ({twin['reference']})." or ""

    def _recover_lost_record(self, line, supplier, paid):
        """The ledger shows one payment of exactly this line that our records do not know: our records were lost.
        Take the ledger's word and mark this line paid."""
        for key, record in paid.items():
            known = self.store.one("SELECT 1 FROM movements m JOIN line_keys k ON k.line_id=m.line_id WHERE k.key=?", key.hex())
            busy = self.store.one("SELECT 1 FROM lines l JOIN line_keys k ON k.line_id=l.id WHERE k.key=?"
                                  " AND l.state IN ('batched','sending')", key.hex())
            if known or busy or (record.count, record.joined, record.total) != (1, len(paid), line["cents"]):
                return False
        names, payee = [k.hex() for k in paid], bytes.fromhex(supplier["payee_hash"])
        found = {self._ledger(self.ledger.find_payment, payee, k, 1) for k in paid}
        if len(found) > 1:
            return False
        self.store.run("UPDATE lines SET supplier_id=?, key=?, keys=?, seq=1 WHERE id=?", supplier["id"], names[0],
                       json.dumps(names), line["id"])
        self._record_paid(line["id"], found.pop())
        self.store.note("server", f"found line {line['number']} of file {line['file_id']} already paid on the ledger")
        return True

    def _supplier_of(self, account, name):
        row = self.store.one("SELECT s.* FROM suppliers s JOIN accounts a ON a.supplier_id=s.id WHERE a.account=?", account)
        if row:
            return row
        with self.store.change() as db:
            payee = rules.payee_hash(self.company.salt, self.company.id, account).hex()
            db.execute("INSERT INTO suppliers(id, name, payee_hash, state) VALUES(?,?,?,'new')", (account, name, payee))
            db.execute("INSERT INTO accounts VALUES(?,?)", (account, account))
        return self.store.one("SELECT * FROM suppliers WHERE id=?", account)

    def attach_account(self, who, account, supplier_id):
        """A supplier we know now uses another bank account number. The Stellar address does not change."""
        old = self.store.one("SELECT * FROM suppliers WHERE id=?", account)
        target = self.store.one("SELECT * FROM suppliers WHERE id=?", supplier_id)
        if not old or not target or account == supplier_id or old["state"] == "linked":
            raise Problem("Only an account without a linked address can be added to another supplier.")
        with self.store.change() as db:
            db.execute("UPDATE accounts SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("UPDATE lines SET supplier_id=? WHERE supplier_id=?", (supplier_id, account))
            db.execute("DELETE FROM invites WHERE supplier_id=?", (account,))
            db.execute("DELETE FROM suppliers WHERE id=?", (account,))
            self.store.note(who, f"added account ending {account[-4:]} to supplier {target['name']}")
        self.check_lines()

    # ---- Releasing and rejecting held lines ----

    def _held(self, line_id, *kinds):
        line = self.store.one("SELECT * FROM lines WHERE id=?", line_id)
        if not line or line["state"] != "held" or (kinds and line["hold"] not in kinds):
            raise Problem("This line has changed. Look at the page again.")
        return line

    def set_references(self, who, line_id, parts):
        """The clerk says which invoices a line pays: [(invoice number, amount text)]. One part names the whole line;
        with more parts the line is split, and the amounts must add up to the original exactly."""
        line = self._held(line_id, "reference", "many", "unclear")
        parts = [(" ".join(r.split()), a.strip()) for r, a in parts if r.strip() or a.strip()]
        names = [rules.normal_reference(r) for r, _ in parts]
        if not parts or not all(names) or any(len(r) > 140 or set(r) & set(",;+&|") for r, _ in parts):
            raise Problem("Type exactly one invoice number for each part.")
        if len(set(names)) < len(names):
            raise Problem("Each invoice may be named only once.")
        amounts = [line["cents"]] if len(parts) == 1 and not parts[0][1] else [rules.to_cents(a) for _, a in parts]
        if not all(amounts) or sum(amounts) != line["cents"]:
            raise Problem(f"The parts must have plain amounts that add up to exactly {rules.money(line['cents'])}.")
        columns = ("file_id, payment_info_id, instruction_id, end_to_end_id, name, account, account_is_iban, currency,"
                   " original_text, remittance, date, supplier_id")
        with self.store.change() as db:
            for position, ((reference, _), cents) in enumerate(zip(parts, amounts)):
                if position:
                    new = db.execute("SELECT MAX(part)+1 FROM lines WHERE file_id=? AND number=?",
                                     (line["file_id"], line["number"])).fetchone()[0]
                    db.execute(f"INSERT INTO lines({columns}, number, part, reference, shape, cents, amount_text, state)"
                               f" SELECT {columns}, number, ?, ?, 'one', ?, ?, 'held' FROM lines WHERE id=?",
                               (new, reference, cents, rules.money(cents), line_id))
                else:
                    db.execute("UPDATE lines SET reference=?, shape='one', cents=?, amount_text=?, part=MAX(part,?) WHERE id=?",
                               (reference, cents, rules.money(cents), int(len(parts) > 1), line_id))
            what = ", ".join(f"{r} {rules.money(c)}" for (r, _), c in zip(parts, amounts))
            self.store.note(who, f"named the invoices on file {line['file_id']}, line {line['number']}: {what}")
        self.check_lines(line["file_id"])

    def clear_doubt(self, user, line_id, reason, expected=False):
        """An approver says why a line that looks like an earlier payment is another one. With `expected`, equal amounts
        to this supplier (rent, for example) no longer raise the doubt. The same invoice is still never paid again."""
        line, reason = self._held(line_id, "doubt"), " ".join(reason.split())[:200]
        if user["role"] != "approver":
            raise Problem("Only an approver can release this line.")
        if not reason:
            raise Problem("Write the reason.")
        supplier = self._supplier(line["supplier_id"])
        keys = {self._key(supplier, r): r for r in self._hidden_in(line)}
        paid = self._ledger(self.ledger.paid_many, set(keys))
        doubts = self._doubts(line, supplier, [r for k, r in keys.items() if paid[k].count and k.hex() not in json.loads(line["keys"])])
        with self.store.change() as db:
            db.execute("UPDATE lines SET cleared=? WHERE id=?", (json.dumps(json.loads(line["cleared"]) + list(doubts)), line_id))
            if expected:
                db.execute("INSERT OR REPLACE INTO expected VALUES(?,?,?,?)", (supplier["id"], line["cents"], user["name"], reason))
            self.store.note(user["name"], f"released file {line['file_id']}, line {line['number']} ({line['reference']}): {reason}"
                            + (f". Equal payments of {rules.money(line['cents'])} are expected" if expected else ""))
        self.check_lines(line["file_id"])

    def stop_expecting(self, user, supplier_id, cents):
        if user["role"] != "approver":
            raise Problem("Only an approver can change this.")
        self.store.run("DELETE FROM expected WHERE supplier_id=? AND cents=?", supplier_id, cents)
        self.store.note(user["name"], f"no longer expects equal payments of {rules.money(cents)} to {self._supplier(supplier_id)['name']}")

    def try_again(self, who, line_id):
        line = self._held(line_id, "ledger")
        self.store.run("UPDATE lines SET hold=NULL, reason='' WHERE id=?", line_id)
        self.check_lines(line["file_id"])

    def reject(self, who, line_id):
        with self.store.change():
            line = self.store.one("SELECT * FROM lines WHERE id=?", line_id)
            if not line or line["state"] not in ("held", "ready"):
                raise Problem("This line can no longer be rejected.")
            self.store.run("UPDATE lines SET state='refused', code='NARR', hold=NULL, warning='', reason=? WHERE id=?",
                           f"Rejected by {who}. {line['reason']}".strip(), line_id)
            self.store.note(who, f"rejected file {line['file_id']}, line {line['number']}")
        self.check_lines()

    # ---- Batches ----

    def _pay_line(self, line):
        supplier = self.store.one("SELECT * FROM suppliers WHERE id=?", line["supplier_id"])
        return PayLine(tuple(bytes.fromhex(k) for k in json.loads(line["keys"])), line["seq"], bytes.fromhex(supplier["payee_hash"]), line["cents"],
                       supplier["address"])

    def make_batch(self, who, file_id):
        """Freeze the ready lines of a file and ask for approval."""
        self.check_lines(file_id)
        with self.store.change():
            lines = self.store.all("SELECT * FROM lines WHERE file_id=? AND state='ready' ORDER BY number, part", file_id)
            if not lines:
                raise Problem("No line of this file is ready.")
            pay_lines = [self._pay_line(line) for line in lines]
            root = self.ledger.batch_root(pay_lines)
            total = sum(p.cents for p in pay_lines)
            needed = 2 if total > self.company.limit_cents else 1
            seen = self._ledger(self.ledger.batch, root)  # the same lines may still be approved from an earlier try
            expires = seen.expires if seen and seen.live else int(time.time()) + APPROVAL_DAYS * DAY
            batch_id = self.store.run(
                "INSERT INTO batches(file_id, root, total, count, expires, approvals_needed, created_by, state)"
                " VALUES(?,?,?,?,?,?,?,'waiting')", file_id, root.hex(), total, len(lines), expires, needed, who).lastrowid
            self.store.run("UPDATE lines SET state='batched', batch_id=? WHERE file_id=? AND state='ready'", batch_id, file_id)
            for position, line in enumerate(lines):
                self.store.run("INSERT INTO batch_lines VALUES(?,?,?,?)", batch_id, position, line["id"],
                               json.dumps([json.loads(line["keys"]), line["seq"], pay_lines[position].payee.hex(),
                                           line["cents"], pay_lines[position].address]))
            self.store.note(who, f"sent batch {batch_id} for approval: {len(lines)} lines, {rules.money(total)}")
        self.read_batch(batch_id)
        return batch_id

    def _batch_lines(self, batch_id):
        """{line id: PayLine} exactly as frozen when the batch was made."""
        result = {}
        for row in self.store.all("SELECT * FROM batch_lines WHERE batch_id=? ORDER BY position", batch_id):
            keys, seq, payee, cents, address = json.loads(row["frozen"])
            result[row["line_id"]] = PayLine(tuple(bytes.fromhex(k) for k in keys), seq, bytes.fromhex(payee), cents, address)
        return result

    def _batch(self, batch_id):
        batch = self.store.one("SELECT * FROM batches WHERE id=?", batch_id)
        if not batch:
            raise Problem("There is no such batch.")
        return batch

    def read_batch(self, batch_id):
        """Copy the approvals of a batch from the ledger and move the batch on. Returns the batch."""
        batch = self._batch(batch_id)
        if batch["state"] not in ("waiting", "approved"):
            return batch
        view = self._ledger(self.ledger.batch, bytes.fromhex(batch["root"]))
        with self.store.change() as db:
            for address in view.approvers if view and view.live else ():
                user = self.store.one("SELECT name FROM users WHERE address=?", address)
                db.execute("INSERT OR IGNORE INTO approvals(batch_id, address, who) VALUES(?,?,?)",
                           (batch_id, address, user["name"] if user else address))
            if view and not view.live and view.expires == batch["expires"]:
                self._close(batch_id, "expired" if view.expires <= time.time() else "cancelled")
            elif batch["expires"] <= time.time():
                self._close(batch_id, "expired")
            elif view and view.live and len(view.approvers) >= batch["approvals_needed"]:
                db.execute("UPDATE batches SET state='approved' WHERE id=? AND state='waiting'", (batch_id,))
        return self._batch(batch_id)

    def _close(self, batch_id, state):
        """End a batch. Lines that were not sent go back to be judged again."""
        if self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND state='sending'", batch_id):
            return
        self.store.run("UPDATE lines SET state='held', hold=NULL, reason='', batch_id=NULL WHERE batch_id=? AND state='batched'",
                       batch_id)
        self.store.run("UPDATE batches SET state=? WHERE id=?", state, batch_id)

    def withdraw(self, who, batch_id):
        """Take back a batch that nobody has approved yet. After an approval, an approver must cancel it on the ledger."""
        batch = self.read_batch(batch_id)
        if batch["state"] != "waiting" or self.store.one("SELECT 1 FROM approvals WHERE batch_id=?", batch_id):
            raise Problem("This batch already has an approval. An approver can cancel it.")
        with self.store.change():
            self._close(batch_id, "cancelled")
            self.store.note(who, f"took back batch {batch_id}")
        self.check_lines(batch["file_id"])

    # ---- Signing: draft on the server, sign in the person's browser, send from the server ----

    def begin(self, user, purpose, subject=""):
        """Prepare something for this person to sign. Returns what the browser needs."""
        address = user["address"]
        if user["role"] != "approver" or not address:
            raise Problem("Only an approver with an approval key can sign.")
        operation = self._ledger(self._draft_for, purpose, subject, address)
        return self._ask(purpose, subject, operation, address)

    def _draft_for(self, purpose, subject, address):
        if purpose == "approve":
            batch = self.read_batch(int(subject))
            if batch["state"] != "waiting":
                raise Problem("This batch does not need an approval now.")
            first = not self.store.one("SELECT 1 FROM approvals WHERE batch_id=?", batch["id"])
            if first and self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND repeat_by=?", batch["id"], address):
                raise Problem("You released a repeated payment in this batch, so another approver must approve it first.")
            return self.ledger.draft("approve", [address], root=bytes.fromhex(batch["root"]), total=batch["total"],
                                     count=batch["count"], expires=batch["expires"])
        if purpose == "cancel":
            return self.ledger.draft("cancel", [address], root=bytes.fromhex(self._batch(int(subject))["root"]))
        if purpose == "repeat":
            line = self._held(int(subject), "repeat")
            supplier = self.store.one("SELECT * FROM suppliers WHERE id=?", line["supplier_id"])
            return self.ledger.draft("repeat", [address], key=bytes.fromhex(line["key"]), seq=line["seq"],
                                     cents=line["cents"], payee=bytes.fromhex(supplier["payee_hash"]))
        if purpose in ("pause", "resume"):
            return self.ledger.draft(purpose, [address])
        supplier = self._supplier(subject)
        payee = bytes.fromhex(supplier["payee_hash"])
        if purpose == "link":
            row = self.store.one("SELECT * FROM signings WHERE purpose='supplier-signed' AND subject=?", subject)
            if not row or row["expires"] < time.time():
                raise Problem("The supplier has not signed yet, or the signature is too old. Send a new link.")
            operation = json.loads(row["operation"])
            if address not in operation["signers"]:
                raise Problem("The supplier signed for another approver. That approver must confirm, or send a new link.")
            return operation
        if purpose == "request_change":
            if not supplier["new_address"]:
                raise Problem("The supplier has not given a new address.")
            return self.ledger.draft("request_change", [address], payee=payee, new=supplier["new_address"])
        if purpose == "cancel_change":
            return self.ledger.draft("cancel_change", [address], payee=payee)
        raise Problem("Unknown request.")

    def _ask(self, purpose, subject, operation, address):
        payload = self._ledger(self.ledger.payload, operation, address)
        signing_id = secrets.token_urlsafe(18)
        with self.store.change():
            self.store.run("DELETE FROM signings WHERE expires<?", int(time.time()))
            self.store.run("INSERT INTO signings VALUES(?,?,?,?,?)", signing_id, purpose, str(subject),
                           json.dumps(operation), int(time.time()) + SIGNING_SECONDS)
        return {"id": signing_id, "address": address, "payload": base64.b64encode(payload).decode(),
                "entry": self.ledger.unsigned_entry(operation, address) if address.startswith("C") else "",
                "practice": self.ledger.practice, "purpose": purpose}

    def _signed(self, signing_id, address, signature):
        """Take the signing request once, with the signature checked and added."""
        row = self.store.one("SELECT * FROM signings WHERE id=? AND purpose<>'supplier-signed'", signing_id)
        if not row or row["expires"] < time.time():
            raise Problem("This request is too old. Start again.")
        operation = self._ledger(self.ledger.add_signature, json.loads(row["operation"]), address, signature)
        self.store.run("DELETE FROM signings WHERE id=?", signing_id)
        return row, operation

    def finish(self, user, signing_id, signature):
        """Send what the person signed, then bring our records up to date from the ledger."""
        row, operation = self._signed(signing_id, user["address"], signature)
        purpose, subject = row["purpose"], row["subject"]
        tx = self._send_and_wait(operation)
        self.store.note(user["name"], f"signed: {purpose} {subject if purpose != 'link' else '...' + subject[-4:]} ({tx[:12]})")
        if purpose == "approve":
            self.store.run("INSERT OR IGNORE INTO approvals VALUES(?,?,?,?)", int(subject), user["address"], user["name"], tx)
            self.store.run("UPDATE approvals SET tx=? WHERE batch_id=? AND address=?", tx, int(subject), user["address"])
            if self.read_batch(int(subject))["state"] == "approved":
                self.pay_soon(int(subject))
        elif purpose == "cancel":
            self.read_batch(int(subject))
        elif purpose == "repeat":
            self.store.run("UPDATE lines SET repeat_by=? WHERE id=?", user["address"], int(subject))
        elif purpose == "link":
            self.store.run("DELETE FROM signings WHERE purpose='supplier-signed' AND subject=?", subject)
            address = self._ledger(self.ledger.payee, bytes.fromhex(self._supplier(subject)["payee_hash"]))
            self.store.run("UPDATE suppliers SET address=?, state='linked' WHERE id=?", address, subject)
        elif purpose in ("request_change", "cancel_change"):
            change = self._ledger(self.ledger.change, bytes.fromhex(self._supplier(subject)["payee_hash"]))
            if purpose == "cancel_change" or (change and change.ready_at):
                self.store.run("UPDATE suppliers SET new_address=NULL WHERE id=?", subject)
        self.check_lines()
        return tx

    def _send_and_wait(self, operation=None, prepared=None):
        with self.sending:
            prepared = prepared or self._ledger(self.ledger.prepare, operation)
            self._ledger(self.ledger.send, prepared)
            end = time.time() + self.wait_seconds
            while (result := self._ledger(self.ledger.outcome, prepared)) == "unknown" and time.time() < end:
                time.sleep(1)
        if result != "done":
            raise Problem("The ledger did not confirm this. Look again in a minute before you repeat it.")
        return prepared.tx

    # ---- Suppliers ----

    def _supplier(self, supplier_id):
        row = self.store.one("SELECT * FROM suppliers WHERE id=?", supplier_id)
        if not row:
            raise Problem("There is no such supplier.")
        return row

    def invite(self, user, supplier_id):
        """Make a private link. We keep only its hash, so a copy of the database does not reveal it."""
        supplier = self._supplier(supplier_id)
        if user["role"] != "approver" or not user["address"]:
            raise Problem("An approver with an approval key must make the link.")
        token = secrets.token_urlsafe(32)
        with self.store.change():
            self.store.run("DELETE FROM invites WHERE supplier_id=?", supplier_id)
            self.store.run("INSERT INTO invites(token, supplier_id, approver, expires) VALUES(?,?,?,?)",
                           hashlib.sha256(token.encode()).hexdigest(), supplier_id, user["address"],
                           int(time.time()) + INVITE_DAYS * DAY)
            self.store.run("UPDATE suppliers SET state='invited' WHERE id=? AND state='new'", supplier_id)
            self.store.note(user["name"], f"made a supplier link for {supplier['name']}")
        return token

    def invited(self, token):
        """(invite, supplier) for a link that is still good."""
        row = self.store.one("SELECT * FROM invites WHERE token=? AND used=0 AND expires>?",
                             hashlib.sha256(token.encode()).hexdigest(), int(time.time()))
        if not row:
            raise Problem("This link is no longer valid. Ask the company for a new one.")
        return row, self._supplier(row["supplier_id"])

    def supplier_next(self, token, address):
        """What the supplier must sign next: first accept the token if needed, then the link or the change."""
        invite, supplier = self.invited(token)
        address = rules.stellar_address(address)
        if not address:
            raise Problem("This is not a Stellar address. It starts with G or C.")
        payee = bytes.fromhex(supplier["payee_hash"])
        if self._ledger(self.ledger.needs_token, address):
            operation = self._ledger(self.ledger.draft, "accept_token", [address], address=address)
            return self._ask("accept_token", supplier["id"], operation, address)
        current = self._ledger(self.ledger.payee, payee)
        if not current:
            operation = self._ledger(self.ledger.draft, "link", [address, invite["approver"]], payee=payee, address=address)
            return self._ask("link", supplier["id"], operation, address)
        if current == address:
            raise Problem("This address is already linked.")
        self.store.run("UPDATE suppliers SET new_address=? WHERE id=?", address, supplier["id"])
        operation = self._ledger(self.ledger.draft, "request_change", [current], payee=payee, new=address)
        return self._ask("request_change", supplier["id"], operation, current) | {"change": True}

    def supplier_signed(self, token, signing_id, address, signature):
        """Returns 'next' when another signature is needed, else 'done'."""
        _, supplier = self.invited(token)
        asked = self.store.one("SELECT * FROM signings WHERE id=? AND subject=?", signing_id, supplier["id"])
        if not asked:
            raise Problem("This request is too old. Start again.")
        row, operation = self._signed(signing_id, address, signature)
        if row["purpose"] == "accept_token":
            self._send_and_wait(operation)
            return "next"
        with self.store.change():
            if row["purpose"] == "link":  # keep it until the approver has compared the address and signed as well
                self.store.run("DELETE FROM signings WHERE purpose='supplier-signed' AND subject=?", supplier["id"])
                self.store.run("INSERT INTO signings VALUES(?,?,?,?,?)", secrets.token_urlsafe(18), "supplier-signed",
                               supplier["id"], json.dumps(operation), int(time.time()) + INVITE_DAYS * DAY)
                self.store.run("UPDATE suppliers SET address=?, state='signed' WHERE id=?", address, supplier["id"])
        if row["purpose"] == "request_change":
            self._send_and_wait(operation)
            self.store.run("UPDATE suppliers SET new_address=NULL WHERE id=?", supplier["id"])
        self._use_invite(token, supplier, "signed with the supplier's own wallet")
        return "done"

    def supplier_lost_wallet(self, token):
        """The supplier cannot sign with the old address. Two approvers must then agree to the new one."""
        _, supplier = self.invited(token)
        if not supplier["new_address"]:
            raise Problem("Choose the new address first.")
        self._use_invite(token, supplier, "asked for a new address without the old wallet")

    def _use_invite(self, token, supplier, what):
        self.store.run("UPDATE invites SET used=1 WHERE token=?", hashlib.sha256(token.encode()).hexdigest())
        self.store.note(f"supplier {supplier['name']}", what)

    def finish_changes(self):
        """Apply address changes whose waiting time is over."""
        for supplier in self.store.all("SELECT * FROM suppliers WHERE state='linked'"):
            payee = bytes.fromhex(supplier["payee_hash"])
            change = self.ledger.change(payee)
            if change and change.ready_at and change.ready_at <= time.time():
                with self.sending:
                    self._send_and_wait(prepared=self.ledger.prepare_apply_change(payee))
                self.store.run("UPDATE suppliers SET address=? WHERE id=?", self.ledger.payee(payee), supplier["id"])
                self.store.note("server", f"used the new address of {supplier['name']} after the waiting time")

    # ---- Paying ----

    def pay(self, batch_id):
        """Pay every line of an approved batch. May be called again at any time; it continues where it stopped."""
        with self.sending:
            self.settle_open_sends()
            batch = self.read_batch(batch_id)
            if batch["state"] != "approved":
                return
            self.store.run("UPDATE batches SET problem=NULL WHERE id=?", batch_id)
            frozen = self._batch_lines(batch_id)
            try:
                while waiting := self._next_lines(batch_id):
                    self._pay_lines(batch, waiting, frozen)
                    if self.store.one("SELECT 1 FROM sends WHERE state='sending'"):
                        break  # no final answer yet; the next round asks again
            except LedgerDown:
                self.store.run("UPDATE batches SET problem=? WHERE id=?",
                               "The ledger cannot be reached. The server will try again by itself.", batch_id)
            except LedgerRefused as e:
                self.store.run("UPDATE batches SET problem=? WHERE id=?", f"The ledger refused: {e}", batch_id)
            self._finish_batch(batch_id)

    def _next_lines(self, batch_id):
        """The next lines to send together. Each transaction that the ledger could not carry out halves the number."""
        failed = self.store.one("SELECT COUNT(*) AS n FROM sends WHERE batch_id=? AND state='failed'", batch_id)["n"]
        rows = self.store.all("SELECT id, keys FROM lines WHERE batch_id=? AND state='batched' ORDER BY number, part LIMIT ?",
                              batch_id, max(1, LINES_PER_PAYMENT >> failed))
        chosen, keys = [], 0
        for row in rows:
            keys += len(json.loads(row["keys"]))
            if chosen and keys > KEYS_PER_PAYMENT:
                break
            chosen.append(row["id"])
        return chosen

    def _pay_lines(self, batch, line_ids, frozen):
        lines = [frozen[i] for i in line_ids]
        try:
            prepared = self.ledger.prepare_pay(bytes.fromhex(batch["root"]), lines, list(frozen.values()))
        except LedgerRefused as e:
            if e.name in BATCH_ERRORS:
                raise
            if len(line_ids) > 1:  # find the bad line, so the others are still paid
                for line_id in line_ids:
                    self._pay_lines(batch, [line_id], frozen)
            elif self._is_paid(lines[0], self.ledger.paid_many(lines[0].keys)):
                self._record_paid(line_ids[0], self.ledger.find_payment(lines[0].payee, lines[0].keys[0], lines[0].seq))
            else:
                self.store.run("UPDATE lines SET state='held', hold='ledger', code='NARR', reason=? WHERE id=?",
                               f"The ledger refused this line: {e}", line_ids[0])
            return
        with self.store.change() as db:  # written before sending: after a crash we know what to look for
            send_id = db.execute("INSERT INTO sends(batch_id, tx, body, valid_until, line_ids, state) VALUES(?,?,?,?,?,'sending')",
                                 (batch["id"], prepared.tx, prepared.body, prepared.valid_until, json.dumps(line_ids))).lastrowid
            db.executemany("UPDATE lines SET state='sending' WHERE id=?", [(i,) for i in line_ids])
        self.ledger.send(prepared)
        _test_pause()
        self._settle(self.store.one("SELECT * FROM sends WHERE id=?", send_id))

    def settle_open_sends(self):
        """After a crash or lost network: ask the ledger what became of everything we had sent."""
        for send in self.store.all("SELECT * FROM sends WHERE state='sending' ORDER BY id"):
            self._settle(send)

    def _settle(self, send):
        """Wait for a final answer about one sent transaction, then record what the ledger says about each line."""
        prepared = Prepared(send["tx"], send["body"], send["valid_until"])
        end = time.time() + self.wait_seconds
        while (result := self.ledger.outcome(prepared)) == "unknown":
            if time.time() > end:
                return  # still open; the next round asks again
            self.ledger.send(prepared)  # the same signed transaction can only ever count once
            time.sleep(1)
        frozen = self._batch_lines(send["batch_id"])
        line_ids = json.loads(send["line_ids"])
        paid = self.ledger.paid_many({k for i in line_ids for k in frozen[i].keys})
        with self.store.change():
            for line_id in line_ids:
                if self._is_paid(frozen[line_id], paid):
                    self._record_paid(line_id, send["tx"])
                elif result == "failed" and len(line_ids) == 1:
                    self.store.run("UPDATE lines SET state='held', hold='ledger', code='NARR', reason=? WHERE id=?",
                                   "The ledger could not carry out this payment.", line_id)
                else:
                    self.store.run("UPDATE lines SET state='batched' WHERE id=? AND state='sending'", line_id)
            self.store.run("UPDATE sends SET state=? WHERE id=?", {"done": "done", "failed": "failed"}.get(result, "lost"), send["id"])

    @staticmethod
    def _is_paid(line, paid):
        """The ledger's word: every key of the line carries this line's payment."""
        return all(paid[k].covers(line) for k in line.keys)

    def _record_paid(self, line_id, tx):
        """One paid line and one movement, together. The unique event stops a second record of the same payment."""
        with self.store.change() as db:
            line = db.execute("SELECT * FROM lines WHERE id=?", (line_id,)).fetchone()
            tx = tx or "no longer listed by the ledger service"
            db.execute("UPDATE lines SET state='paid', hold=NULL, code='', reason='', warning='', tx=? WHERE id=?", (tx, line_id))
            db.execute("INSERT INTO movements(kind, cents, line_id, tx, event, at) VALUES('payment',?,?,?,?,?)",
                       (line["cents"], line_id, tx, f"{line['key']}:{line['seq']}", now()))

    def _finish_batch(self, batch_id):
        if not self.store.one("SELECT 1 FROM lines WHERE batch_id=? AND state IN ('batched','sending')", batch_id):
            self.store.run("UPDATE batches SET state='done' WHERE id=? AND state='approved'", batch_id)
            self.store.run("UPDATE lines SET batch_id=NULL WHERE batch_id=? AND state='held'", batch_id)

    def recover(self):
        """Run at start and then regularly: finish what was open, using the ledger as the truth."""
        if not self.ledger.is_open():
            return
        with self.sending:
            self.settle_open_sends()
            for batch in self.store.all("SELECT id FROM batches WHERE state IN ('waiting','approved') ORDER BY id"):
                if self.read_batch(batch["id"])["state"] == "approved":
                    self.pay(batch["id"])
            self.finish_changes()
        self.check_lines()

    # ---- Statement and status report ----

    def book_balance(self):
        """(balance at the last statement, movements since then)."""
        last = self.store.one("SELECT * FROM statements ORDER BY id DESC LIMIT 1")
        opening = last["closing"] if last else self._ledger(self.ledger.opening_cents)
        moves = self.store.all(
            "SELECT m.*, l.payment_info_id, l.instruction_id, l.end_to_end_id, l.name, l.account, l.account_is_iban,"
            " l.original_text, l.remittance, l.reference, f.msg_id FROM movements m LEFT JOIN lines l ON l.id=m.line_id LEFT JOIN files f ON f.id=l.file_id"
            " WHERE m.statement_id IS NULL ORDER BY m.id")
        return opening, moves

    def read_deposits(self):
        found, cursor = self._ledger(self.ledger.deposits, self.store.get("deposit_cursor"))
        with self.store.change() as db:
            for event, cents, tx in found:
                db.execute("INSERT OR IGNORE INTO movements(kind, cents, tx, event, at) VALUES('deposit',?,?,?,?)",
                           (cents, tx, event, now()))
            self.store.put("deposit_cursor", cursor)

    def make_statement(self, who):
        """Close the period: everything since the last statement. Each movement is on exactly one statement."""
        with self.sending:
            self.settle_open_sends()
            if self.store.one("SELECT 1 FROM sends WHERE state='sending'"):
                raise Problem("A payment is still on its way. Try again in a minute.")
            self.read_deposits()
            opening, moves = self.book_balance()
            if not moves:
                raise Problem("Nothing has moved since the last statement.")
            closing = self._ledger(self.ledger.balance)
            with self.store.change():
                made_at = now()
                last = self.store.one("SELECT MAX(id) AS id FROM statements")["id"] or 0
                try:
                    xml = statement.bank_statement(last + 1, self.company.account, self.company.currency, opening,
                                                   closing, moves, made_at, self.ledger.label, self.company.id)
                except statement.NotBalanced as e:
                    raise Problem(f"No statement was made, because our records and the ledger differ. {e} "
                                  "If our records were lost, upload the earlier payment files again.") from e
                self.store.run("INSERT INTO statements VALUES(?,?,?,?,?)", last + 1, opening, closing, xml, made_at)
                self.store.db.executemany("UPDATE movements SET statement_id=? WHERE id=?", [(last + 1, m["id"]) for m in moves])
                self.store.note(who, f"made statement {last + 1}")
        return last + 1

    def status_report(self, file_id):
        file = self.store.one("SELECT * FROM files WHERE id=?", file_id)
        if not file or not file["version"].startswith("pain.001") or not file["msg_id"]:
            raise Problem("A status report exists only for bank payment files (pain.001).")
        lines = self.store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file_id)
        return statement.status_report(file, lines, now())


def _test_pause():
    """Only for the crash test: stop between sending and recording, so the test can kill the server there."""
    seconds = os.environ.get("BANKFILE_TEST_PAUSE_AFTER_SEND")
    if seconds:
        print("TEST: sent, not yet recorded", flush=True)
        time.sleep(float(seconds))
