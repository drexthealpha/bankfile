"""The guided demo: one person plays everybody on one page, with a fresh company each time.

It uses the real server, but the page says who it plays. So it is off unless asked for, runs only on this computer, and
never touches the data of a real company."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from flask import abort, g, request

from ..api import download
from .steps import FILES, sample, steps
from .tricks import tricks

if TYPE_CHECKING:
    from sqlite3 import Row

    from flask import Flask, Response

    from ..service import Service

DEMO_COIN, DEMO_OPENING = "USD", 2000_00  # a test dollar of our own, and too few of them for the later bills
PEOPLE = ("ana", "ben", "carla", "dora")


def add_demo(app: Flask, service: Service, start_session: Callable, pages: str) -> Any:
    """Adds the steps of the demo to the web server."""
    store = service.store
    ledger: Any = service.ledger

    def person(name: str) -> Any:
        return store.one("SELECT * FROM users WHERE name=?", name if name in PEOPLE else "ana")

    @app.before_request
    def play() -> None:
        """The demo page names the person it plays in a header."""
        if g.session and (name := request.headers.get("X-Demo-Person")):
            g.user = person(name)

    @app.post("/api/demo/start")
    def start() -> dict:
        return {"token": start_session(person("ana")["id"])}

    @app.post("/api/demo/again")
    def again() -> dict:
        """A new demo company, when the keys of this one are in another browser. The program starts itself again."""
        if not g.session:
            abort(401)
        threading.Timer(0.3, os.execve, [sys.executable, sys.orig_argv, os.environ | {"BANKFILE_OPEN": "0"}]).start()
        return {}

    @app.post("/api/demo/as/<name>")
    def play_as(name: str) -> dict:
        """Look at the normal pages as one of the people."""
        if not g.session:
            abort(401)
        store.run("UPDATE sessions SET user_id=? WHERE token=?", person(name)["id"], g.session["token"])
        return {}

    @app.get("/api/demo/files/<name>")
    def demo_file(name: str) -> Response:
        return download(sample(name, ledger.practice), name) if name in FILES else abort(404)

    @app.get("/api/demo/state")
    def state() -> dict:
        if not g.session:
            abort(401)
        return {
            "open": ledger.is_open(),
            "begun": store.one("SELECT 1 FROM users WHERE address IS NOT NULL") is not None,
            "progress": ledger.progress,
            "contract": getattr(ledger, "state", {}).get("contract", ""),
            "files": [_file(f) for f in store.all("SELECT * FROM files ORDER BY id")],
        }

    def _file(file: Row) -> dict:
        lines = store.all("SELECT * FROM lines WHERE file_id=? ORDER BY number, part", file["id"])
        batch = store.one("SELECT * FROM batches WHERE file_id=? ORDER BY id DESC LIMIT 1", file["id"])
        return {
            "id": file["id"],
            "name": file["filename"],
            "lines": [
                {k: line[k] for k in ("id", "name", "account", "reference", "cents", "state", "hold", "reason", "key")}
                | {"tx": ledger.explorer(line["tx"])}
                for line in lines
            ],
            "batch": batch
            and {k: batch[k] for k in ("id", "state", "total", "problem")}
            | {"approved_by": [a["who"] for a in store.all("SELECT who FROM approvals WHERE batch_id=?", batch["id"])]},
        }

    known = steps(service, person, pages) | tricks(service, person)

    @app.post("/api/demo/do/<step>")
    def do(step: str) -> dict:
        if not g.session:
            abort(401)
        return known[step]() if step in known else abort(404)
