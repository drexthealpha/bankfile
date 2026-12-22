"""Uploaded files, their lines and their batches."""

import json

from flask import Response, abort, g, redirect, render_template, request, url_for

from bankfiles import table

from ..core import Problem
from . import xml_file


def add_files(app, service, needs):
    store = service.store

    @app.post("/files")
    @needs("preparer")
    def upload():
        file = request.files.get("file")
        if not file or not file.filename:
            raise Problem("Choose a file first.")
        return redirect(url_for("file_page", file_id=service.upload(g.user["name"], file.filename, file.read())))

    @app.get("/files/<int:file_id>")
    @needs()
    def file_page(file_id):
        file = store.one("SELECT * FROM files WHERE id=?", file_id) or abort(404)
        for batch in store.all("SELECT id FROM batches WHERE file_id=? AND state IN ('waiting','approved')", file_id):
            service.read_batch(batch["id"])
        lines = store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file_id)
        batches = store.all("SELECT * FROM batches WHERE file_id=? ORDER BY id DESC", file_id)
        approvals = {b["id"]: store.all("SELECT * FROM approvals WHERE batch_id=?", b["id"]) for b in batches}
        return render_template(
            "file.html", file=file, lines=lines, batches=batches, approvals=approvals, notes=json.loads(file["notes"])
        )

    @app.route("/files/<int:file_id>/columns", methods=["GET", "POST"])
    @needs("preparer")
    def columns(file_id):
        """The clerk confirms which column is which. Asked once per header row."""
        file = store.one("SELECT * FROM files WHERE id=? AND state='columns'", file_id)
        if not file:
            return redirect(url_for("file_page", file_id=file_id))
        form = request.form
        answers = {k: form[k] for k in ("sheet", "encoding", "delimiter", "decimal", "date_order") if form.get(k)}
        if form.get("currency_text", "").strip() and not form.get("currency_column"):
            answers["currency"] = form["currency_text"].strip().upper()
        chosen, look, asked = {}, None, False
        if form and all(form.get(k, "") == form.get("shown_" + k, "") for k in ("sheet", "encoding", "delimiter")):
            picked = {f: form.get("currency_column" if f == "currency" else f, "") for f in table.FIELDS}
            chosen = {f: int(at) for f, at in picked.items() if at.isdigit()}
            header_row = int(form["header_row"]) if form.get("header_row", "").isdigit() else None
            try:
                service.confirm_columns(g.user["name"], file_id, chosen, header_row, answers)
                return redirect(url_for("file_page", file_id=file_id))
            except table.NeedsMapping as e:
                look, asked = e.look, True
        look = look or table.layout(file["raw"], *(answers.get(k, "") for k in ("sheet", "encoding", "delimiter")))
        return render_template(
            "columns.html", file=file, look=look, chosen=chosen or look.suggested, answers=answers, asked=asked
        )

    @app.post("/files/<int:file_id>/columns/again")
    @needs("preparer")
    def columns_again(file_id):
        service.choose_columns_again(g.user["name"], file_id)
        return redirect(url_for("columns", file_id=file_id))

    @app.get("/files/<int:file_id>/results")
    @needs()
    def results(file_id):
        name, data = service.table_with_results(file_id)
        kind = (
            "text/csv"
            if name.lower().endswith((".csv", ".tsv", ".txt"))
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        answer = Response(data, mimetype=kind)
        answer.headers.set("Content-Disposition", "attachment", filename=f"paid-{name}")
        return answer

    @app.post("/files/<int:file_id>/batch")
    @needs("preparer")
    def make_batch(file_id):
        service.make_batch(g.user["name"], file_id)
        return redirect(url_for("file_page", file_id=file_id))

    @app.post("/files/<int:file_id>/check")
    @needs()
    def check(file_id):
        service.check_lines(file_id)
        return redirect(url_for("file_page", file_id=file_id))

    @app.get("/files/<int:file_id>/status.xml")
    @needs()
    def status_file(file_id):
        return xml_file(service.status_report(file_id), f"status-file-{file_id}.pain.002.xml")

    @app.post("/batches/<int:batch_id>/withdraw")
    @needs("preparer")
    def withdraw(batch_id):
        service.withdraw(g.user["name"], batch_id)
        return redirect(url_for("file_page", file_id=service._batch(batch_id)["file_id"]))

    @app.post("/lines/<int:line_id>/<action>")
    @needs()
    def line_action(line_id, action):
        line = store.one("SELECT * FROM lines WHERE id=?", line_id) or abort(404)
        if action == "reference":
            service.set_references(
                g.user["name"], line_id, list(zip(request.form.getlist("reference"), request.form.getlist("amount")))
            )
        elif action == "clear":
            service.clear_doubt(g.user, line_id, request.form.get("reason", ""), bool(request.form.get("expected")))
        elif action == "reject":
            service.reject(g.user["name"], line_id)
        elif action == "again":
            service.try_again(g.user["name"], line_id)
        else:
            abort(404)
        return redirect(url_for("file_page", file_id=line["file_id"]))
