"""Reading uploaded files into lines, and giving a table back with the results."""

import hashlib
import json
import os
from dataclasses import asdict

import bankfiles
from bankfiles import table, table_writer

from . import rules
from .core import Part, Problem, ask_ledger
from .store import now


class Files(Part):
    def __init__(self, shared, judging):
        super().__init__(shared)
        self.judging = judging

    def upload(self, who, filename, data):
        """Store a file and judge every line. Nothing is paid here."""
        if not ask_ledger(self.ledger.is_open):
            raise Problem("Open the company account first.")
        filename = os.path.basename(filename.replace("\\", "/"))[:100] or "file"
        digest = hashlib.sha256(data).hexdigest()
        with self.store.change() as db:
            for same in self.store.all("SELECT * FROM files WHERE digest=? ORDER BY id DESC", digest):
                if self.store.one(
                    "SELECT 1 FROM lines WHERE file_id=? AND state IN ('batched','sending','paid')", same["id"]
                ):
                    raise Problem(
                        f"This exact file was already uploaded on {same['uploaded_at'][:10]}, as file {same['id']}, "
                        "and payments from it were made or are waiting."
                    )
                if same["state"] == "columns":
                    return same["id"]
            file_id = db.execute(
                "INSERT INTO files(digest, filename, msg_id, version, state, raw, uploaded_by, uploaded_at)"
                " VALUES(?,?,'','','columns',?,?,?)",
                (digest, filename, data, who, now()),
            ).lastrowid
            # Nothing was paid from an earlier copy, so the new copy takes its place.
            db.execute(
                "UPDATE lines SET state='refused', hold=NULL, code='AM05', reason=? WHERE state IN ('ready','held')"
                " AND file_id IN (SELECT id FROM files WHERE digest=? AND id<>?)",
                (f"Uploaded again as file {file_id}.", digest, file_id),
            )
        self._read_file(who, file_id)
        return file_id

    def _read_file(self, who, file_id, mapping=None):
        """Read a stored file into lines. A table whose columns nobody confirmed yet stays in the state 'columns'."""
        file = self.store.one("SELECT * FROM files WHERE id=?", file_id)
        data, filename = file["raw"], file["filename"]
        try:
            reader = bankfiles.reader_for(data, filename)
            options = {}
            if reader is table:
                mapping = mapping or table.recall(self.store, data)
                options["mapping"] = mapping
            parsed = reader.read(data, filename, self.company.currency, **options)
            others = {rules.normal_account(a) for a in parsed.debtor_accounts} - {self.company.account}
            if others:
                raise bankfiles.BadFile(
                    "The file pays from another account than this company's account.",
                    "AC01",
                    parsed.msg_id,
                    parsed.version,
                )
        except table.NeedsMapping as e:
            self.store.run("UPDATE files SET version=? WHERE id=?", e.version, file_id)
            self.store.note(who, f"uploaded file {file_id}, waiting for its columns to be confirmed")
            return
        except bankfiles.BadFile as e:
            self.store.run(
                "UPDATE files SET state='refused', msg_id=?, version=?, code=?, reason=? WHERE id=?",
                e.msg_id,
                e.version,
                e.code,
                e.reason,
                file_id,
            )
            self.store.note(who, f"uploaded file {file_id}, refused: {e.reason}")
            return
        with self.store.change() as db:
            if self.store.one("SELECT state FROM files WHERE id=?", file_id)["state"] != "columns":
                raise Problem("The columns of this file were already confirmed.")
            db.execute(
                "UPDATE files SET state='open', msg_id=?, version=?, notes=?, mapping=? WHERE id=?",
                (
                    parsed.msg_id or f"FILE-{file_id}",
                    parsed.version,
                    json.dumps(parsed.notes),
                    json.dumps(asdict(mapping)) if mapping else None,
                    file_id,
                ),
            )
            for line in parsed.lines:
                self._insert_line(db, file_id, line)
            self.store.note(who, f"uploaded file {file_id} with {len(parsed.lines)} lines")
        self.judging.check_lines(file_id)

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
        """The columns were wrong. Possible until somebody approved a batch of the file."""
        with self.store.change() as db:
            used = self.store.one(
                "SELECT 1 FROM lines WHERE file_id=? AND (state IN ('batched','sending','paid') OR id IN"
                " (SELECT line_id FROM batch_lines b JOIN approvals a ON a.batch_id=b.batch_id))",
                file_id,
            )
            if used or not self.store.one(
                "SELECT 1 FROM files WHERE id=? AND state='open' AND mapping IS NOT NULL", file_id
            ):
                raise Problem("The columns of this file can no longer be changed.")
            db.execute("UPDATE lines SET batch_id=NULL WHERE file_id=?", (file_id,))
            db.execute("DELETE FROM batch_lines WHERE batch_id IN (SELECT id FROM batches WHERE file_id=?)", (file_id,))
            db.execute("DELETE FROM batches WHERE file_id=?", (file_id,))
            db.execute("DELETE FROM lines WHERE file_id=?", (file_id,))
            db.execute("UPDATE files SET state='columns', mapping=NULL WHERE id=?", (file_id,))
            self.store.note(who, f"wants to choose the columns of file {file_id} again")

    def table_with_results(self, file_id):
        """(file name, the uploaded table with Status, Date and Receipt added). Everything else in it stays as it was."""
        file = self.store.one("SELECT * FROM files WHERE id=? AND mapping IS NOT NULL", file_id)
        if not file:
            raise Problem("Only a CSV or Excel file can be given back with results.")
        rows = {}
        for line in self.store.all(
            "SELECT l.*, m.at FROM lines l LEFT JOIN movements m ON m.line_id=l.id WHERE l.file_id=?"
            " ORDER BY l.number, l.part",
            file_id,
        ):
            rows.setdefault(line["number"], []).append(line)
        results = {number: self._table_result(parts) for number, parts in rows.items()}
        try:
            return file["filename"], table_writer.write(
                file["raw"], table.Mapping(**json.loads(file["mapping"])), results
            )
        except bankfiles.BadFile as e:
            raise Problem(e.reason) from e

    @staticmethod
    def _table_result(parts):
        words = {
            "ready": "Ready",
            "held": "Held",
            "refused": "Refused",
            "batched": "Waiting for approval",
            "sending": "Being paid",
        }
        paid = [p for p in parts if p["state"] == "paid"]
        texts = (
            ["Paid"]
            if len(paid) == len(parts)
            else [
                ("Paid " + p["reference"]) if p["state"] == "paid" else f"{words[p['state']]}. {p['reason']}".strip()
                for p in parts
            ]
        )
        return table_writer.Result(
            "; ".join(texts),
            max((p["at"][:10] for p in paid), default=""),
            " ".join(dict.fromkeys(p["tx"] for p in paid)),
        )

    def _insert_line(self, db, file_id, line):
        account, cents = rules.normal_account(line.supplier_id), rules.to_cents(line.amount_text)
        problem = line.problem or self._line_problem(line, account, cents)
        code, reason = problem or ("", "")
        db.execute(
            "INSERT INTO lines(file_id, number, payment_info_id, instruction_id, end_to_end_id, name, account,"
            " account_is_iban, amount_text, cents, currency, reference, original_text, remittance, shape, date, salary,"
            " state, code, reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                file_id,
                line.row,
                line.payment_info_id,
                line.instruction_id,
                line.end_to_end_id,
                line.name,
                account,
                line.supplier_is_iban,
                line.amount_text,
                cents,
                line.currency,
                line.reference,
                line.reference,
                json.dumps(line.remittance),
                self._shape(line),
                line.date,
                line.salary,
                "refused" if problem else "held",
                code,
                reason,
            ),
        )

    @staticmethod
    def _shape(line):
        """Whether the line names exactly one invoice. Only then may it get a payment key without a person."""
        shape = rules.looks_like(line.reference)
        if line.salary:  # the text says for what, such as "Gehalt September 2026", and nobody may be paid twice for it
            return "none" if shape == "none" else "text"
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
            return (
                "AM03",
                f"The currency is {line.currency or 'missing'}. This account pays only {self.company.currency}.",
            )
        if cents is None:
            return (
                "AM12",
                f"The amount {line.amount_text or '(empty)'} is not a plain amount with at most two decimals.",
            )
        if cents == 0:
            return "AM01", "The amount is zero."
        if not account:
            return "AC01", "The supplier's account number is missing."
        if line.supplier_is_iban and not rules.iban_ok(account):
            return "AC01", "The supplier's IBAN is wrong: its check digits do not fit."
        return None
