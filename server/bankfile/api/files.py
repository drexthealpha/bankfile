"""Uploaded files, their lines and their batches."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from flask import abort, g, request

from bankfiles import table

from ..core import Problem
from ..rules import numbers_in
from . import download, rows

if TYPE_CHECKING:
    from flask import Flask, Response

    from ..service import Service


def add_files(app: Flask, service: Service, needs: Callable) -> Any:
    store = service.store

    def found(file_id: int) -> Any:
        return store.one("SELECT * FROM files WHERE id=?", file_id) or abort(404)

    @app.post("/api/files")
    @needs("preparer")
    def upload() -> dict:
        file = request.files.get("file")
        if not file or not file.filename:
            raise Problem("Choose a file first.")
        file_id = service.files.upload(g.user["name"], file.filename, file.read())
        service.batches.send_ready(file_id)
        return {"id": file_id}

    @app.get("/api/files/<int:file_id>")
    @needs()
    def file_page(file_id: int) -> dict:
        file = dict(found(file_id))
        for batch in store.all("SELECT id FROM batches WHERE file_id=? AND state IN ('waiting','approved')", file_id):
            service.batches.read(batch["id"])
        lines = rows(store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file_id))
        for line in lines:
            line["numbers"] = numbers_in(line["original_text"])
            line["parts"] = service.batches.passed_on(line["id"])
            line["link"] = service.ledger.explorer(line["tx"])
            for unused in ("remittance", "keys", "key", "cleared"):
                del line[unused]
        batches = rows(store.all("SELECT * FROM batches WHERE file_id=? ORDER BY id DESC", file_id))
        for batch in batches:
            given = rows(store.all("SELECT address, who, tx FROM approvals WHERE batch_id=?", batch["id"]))
            batch["approvals"] = [a | {"link": service.ledger.explorer(a["tx"])} for a in given]
            batch["linkers"] = json.loads(batch["linkers"])
        kept = ("id", "filename", "msg_id", "version", "state", "code", "reason", "uploaded_at", "uploaded_by")
        shown = {k: file[k] for k in kept} | {"notes": json.loads(file["notes"]), "table": bool(file["mapping"])}
        return {"file": shown, "lines": lines, "batches": batches}

    @app.route("/api/files/<int:file_id>/columns", methods=["GET", "POST"])
    @needs("preparer")
    def columns(file_id: int) -> dict:
        """The clerk confirms which column is which. Asked once per header row. Returns the layout, or {} when done."""
        file = found(file_id)
        if file["state"] != "columns":
            return {}
        body = request.get_json() if request.method == "POST" else {}
        answers = {k: str(v) for k, v in body.get("answers", {}).items() if v}
        chosen, look = body.get("chosen", {}), None
        if chosen:
            chosen = {field: int(at) for field, at in chosen.items() if field in table.FIELDS}
            try:
                service.files.confirm_columns(g.user["name"], file_id, chosen, body.get("header_row"), answers)
                service.batches.send_ready(file_id)
                return {}
            except table.NeedsMapping as e:
                look = e.look
        look = look or table.layout(file["raw"], *(answers.get(k, "") for k in ("sheet", "encoding", "delimiter")))
        return {
            "look": asdict(look),
            "chosen": chosen or look.suggested,
            "answers": answers,
        }

    @app.post("/api/files/<int:file_id>/columns/again")
    @needs("preparer")
    def columns_again(file_id: int) -> dict:
        for batch in store.all("SELECT id FROM batches WHERE file_id=? AND state='waiting'", file_id):
            service.batches.withdraw(g.user["name"], batch["id"])
        service.files.choose_columns_again(g.user["name"], file_id)
        return {}

    @app.get("/api/files/<int:file_id>/results")
    @needs()
    def results(file_id: int) -> Response:
        name, data = service.files.table_with_results(file_id)
        text = name.lower().endswith((".csv", ".tsv", ".txt"))
        kind = "text/csv" if text else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return download(data, f"paid-{name}", kind)

    @app.get("/api/files/<int:file_id>/status.xml")
    @needs()
    def status_file(file_id: int) -> Response:
        return download(service.books.status_report(file_id), f"status-file-{file_id}.pain.002.xml")

    @app.post("/api/files/<int:file_id>/batch")
    @needs("preparer")
    def make_batch(file_id: int) -> dict:
        return {"batch": service.batches.make(g.user["name"], file_id)}

    @app.get("/api/batches/<int:batch_id>/to-follow")
    @needs("preparer", "approver")
    def to_follow(batch_id: int) -> dict:
        return service.paying.to_follow(batch_id)

    @app.post("/api/batches/<int:batch_id>/withdraw")
    @needs("preparer")
    def withdraw(batch_id: int) -> dict:
        service.batches.withdraw(g.user["name"], batch_id)
        return {}

    @app.post("/api/lines/<int:line_id>/<action>")
    @needs()
    def line_action(line_id: int, action: str) -> dict:
        body, who = request.get_json(), g.user["name"]
        if g.user["role"] != ("approver" if action in ("clear", "bank") else "preparer"):
            abort(403)
        line = store.one("SELECT * FROM lines WHERE id=?", line_id) or abort(404)
        if action == "reference":
            parts = [(str(p.get("reference", "")), str(p.get("amount", ""))) for p in body["parts"]]
            service.releasing.set_references(who, line_id, parts)
        elif action == "clear":
            service.releasing.clear_doubt(g.user, line_id, str(body.get("reason", "")))
        elif action == "reject":
            service.releasing.reject(who, line_id)
        elif action == "bank":
            service.releasing.paid_at_bank(who, line_id)
        elif action == "again":
            service.releasing.try_again(who, line_id)
        else:
            abort(404)
        service.batches.send_ready(line["file_id"])
        return {}
