"""Start the server: python -m bankfile. Set a new password: python -m bankfile password NAME."""
import json
import os
import secrets
import sys
import threading
import traceback
from pathlib import Path

from waitress import serve

from . import rules
from .ledger import LedgerDown
from .service import Company, Problem, Service
from .store import Store
from .web import create_app, hash_password

HERE = Path(__file__).resolve().parent.parent
FIRST_USERS = (("ana", "preparer"), ("ben", "approver"), ("carla", "approver"))


def load_company(folder: Path) -> Company:
    """The company file holds the secret salt. If it is lost, old invoices look new, so back it up."""
    path = folder / "company.json"
    if not path.exists():
        account = rules.normal_account(os.environ.get("BANKFILE_ACCOUNT", "NL91ABNA0417164300"))
        limit = rules.to_cents(os.environ.get("BANKFILE_LIMIT", "1000.00"))
        if not rules.iban_ok(account) or limit is None:
            sys.exit("BANKFILE_ACCOUNT must be an IBAN and BANKFILE_LIMIT an amount such as 1000.00.")
        values = {"id": secrets.token_hex(8), "name": os.environ.get("BANKFILE_COMPANY", "Demo Company"),
                  "account": account, "currency": "EUR", "limit_cents": limit, "salt": secrets.token_hex(32)}
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(values, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
    values = json.loads(path.read_text())
    return Company(values["id"], values["name"], values["account"], values["currency"], values["limit_cents"],
                   bytes.fromhex(values["salt"]))


def load_ledger(folder: Path):
    kind, wait = os.environ.get("BANKFILE_LEDGER", "testnet"), int(os.environ.get("BANKFILE_CHANGE_WAIT", "300"))
    if kind == "practice":
        from .ledger.practice import PracticeLedger
        return PracticeLedger(folder / "practice-ledger.db", wait)
    if kind != "testnet":
        sys.exit("BANKFILE_LEDGER must be testnet or practice.")
    from .ledger.soroban import SorobanLedger
    return SorobanLedger(folder, Path(os.environ.get("BANKFILE_WASM", HERE.parent / "contract" / "wasm" / "bankfile.wasm")), wait)


def first_users(store):
    if store.one("SELECT 1 FROM users"):
        return
    print("\nFirst start. These people can sign in. Write the passwords down, they are shown once:")
    for name, role in FIRST_USERS:
        password = secrets.token_urlsafe(9)
        store.run("INSERT INTO users(name, role, password) VALUES(?,?,?)", name, role, hash_password(password))
        print(f"  {name:6} {role:9} {password}")
    print()


class Worker(threading.Thread):
    """Finishes open payments in the background: at start, when an approval arrives, and every 20 seconds."""

    def __init__(self, service):
        super().__init__(daemon=True)
        self.service, self.event = service, threading.Event()

    def wake(self, _batch_id=None):
        self.event.set()

    def run(self):
        while True:
            try:
                self.service.recover()
            except (LedgerDown, Problem) as e:
                print(f"Will try again: {e}", flush=True)
            except Exception:  # the worker must outlive any single fault
                traceback.print_exc()
            self.event.wait(20)
            self.event.clear()


def main():
    folder = Path(os.environ.get("BANKFILE_DATA", HERE / "data"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.umask(0o077)
    store = Store(folder / "bankfile.db")
    if sys.argv[1:2] == ["password"] and len(sys.argv) == 3:
        password = secrets.token_urlsafe(9)
        changed = store.run("UPDATE users SET password=? WHERE name=?", hash_password(password), sys.argv[2]).rowcount
        sys.exit(f"New password for {sys.argv[2]}: {password}" if changed else "There is no such person.")
    service = Service(store, load_ledger(folder), load_company(folder), wait_seconds=75)
    first_users(store)
    worker = Worker(service)
    service.pay_soon = worker.wake
    worker.start()
    host, port = os.environ.get("BANKFILE_HOST", "127.0.0.1"), int(os.environ.get("BANKFILE_PORT", "4310"))
    print(f"Bank file payments on {service.ledger.label}: http://{host}:{port}", flush=True)
    serve(create_app(service, https=os.environ.get("BANKFILE_HTTPS") == "1"), host=host, port=port, threads=8, ident=None)


if __name__ == "__main__":
    main()
