"""Start the server: python -m bankfile
Guided demo, one person plays everyone: python -m bankfile demo
The same without a network: python -m bankfile practice
Set a new password: python -m bankfile password NAME
Add a person: python -m bankfile person NAME preparer|approver|colleague"""

import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from waitress import serve

from . import rules
from .demo import WITHOUT_NETWORK
from .ledger import LedgerDown
from .service import Company, Problem, Service
from .store import Store
from .web import create_app, create_pages, hash_password

HERE = Path(__file__).resolve().parent.parent
FIRST_USERS = (
    ("ana", "preparer"),
    ("ben", "approver"),
    ("carla", "approver"),
    ("dora", "colleague"),
    ("eli", "approver"),
)


def load_company(folder: Path) -> Company:
    """The company file holds the secret salt. If it is lost, old invoices look new, so back it up."""
    path = folder / "company.json"
    if not path.exists():
        currency = {"": "EUR", "EURC": "EUR", "USDC": "USD"}.get(os.environ.get("BANKFILE_ASSET", ""))
        account = rules.normal_account(os.environ.get("BANKFILE_ACCOUNT", "NL91ABNA0417164300"))
        limit = rules.to_cents(os.environ.get("BANKFILE_LIMIT", "1000.00"))
        no_backup = rules.to_cents(os.environ.get("BANKFILE_NO_BACKUP_LIMIT", "100.00"))
        if not rules.iban_ok(account) or limit is None or no_backup is None:
            sys.exit(
                "BANKFILE_ACCOUNT must be an IBAN, and BANKFILE_LIMIT and BANKFILE_NO_BACKUP_LIMIT amounts such as 1000.00."
            )
        if not currency:
            sys.exit("BANKFILE_ASSET must be USDC, EURC or both. Without it the account holds our own test euro.")
        values = {
            "id": secrets.token_hex(8),
            "name": os.environ.get("BANKFILE_COMPANY", "Demo Company"),
            "account": account,
            "currency": currency,
            "limit_cents": limit,
            "no_backup_cents": no_backup,
            "salt": secrets.token_hex(32),
        }
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(values, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
    values = json.loads(path.read_text())
    return Company(**values | {"salt": bytes.fromhex(values["salt"])})


def load_ledger(folder: Path):
    asset = os.environ.get("BANKFILE_ASSET", "")
    kind, wait = os.environ.get("BANKFILE_LEDGER", "testnet"), int(os.environ.get("BANKFILE_CHANGE_WAIT", "300"))
    window = int(os.environ.get("BANKFILE_LIMIT_HOURS", "24")) * 3600
    if kind == "practice":
        from .ledger.practice import PracticeLedger

        if asset:
            sys.exit("The practice ledger holds only its own test euro. Leave BANKFILE_ASSET out.")

        return PracticeLedger(folder / "practice-ledger.db", wait, window)
    if kind != "testnet":
        sys.exit("BANKFILE_LEDGER must be testnet or practice.")
    from .ledger.soroban import SorobanLedger

    return SorobanLedger(
        folder,
        Path(os.environ.get("BANKFILE_WASM", HERE.parent / "contract" / "wasm" / "bankfile.wasm")),
        wait,
        window,
        asset,
    )


def first_users(store, quiet=False, beside=()):
    if store.one("SELECT 1 FROM users"):
        return
    if known := [user for other in beside for user in other.all("SELECT name, role, password FROM users")]:
        store.db.executemany("INSERT INTO users(name, role, password) VALUES(:name,:role,:password)", map(dict, known))
        print("The same people sign in here with the same passwords.")
        return
    if quiet:
        for name, role in FIRST_USERS:
            store.run(
                "INSERT INTO users(name, role, password) VALUES(?,?,?)",
                name,
                role,
                hash_password(secrets.token_urlsafe(24)),
            )
        return
    print("\nFirst start. These people can sign in. Write the passwords down, they are shown once:")
    for name, role in FIRST_USERS:
        password = secrets.token_urlsafe(9)
        store.run("INSERT INTO users(name, role, password) VALUES(?,?,?)", name, role, hash_password(password))
        print(f"  {name:6} {role:9} {password}")
    print()


def check_name(store, site):
    """Passkeys work only under the name they were made at, so a new name must be a decision."""
    name, old = urlsplit(site).hostname, store.get("site_name")
    count = store.one("SELECT COUNT(*) AS n FROM wallets WHERE address IS NOT NULL")["n"]
    if old and old != name and count and os.environ.get("BANKFILE_ACCEPT_NEW_NAME") != "1":
        sys.exit(
            f"{count} supplier wallets were made at {old}. Their passkeys will not work at {name}: only suppliers with a backup "
            "could still reach their money. Set BANKFILE_PAGES back, or BANKFILE_ACCEPT_NEW_NAME=1 to go on."
        )
    store.put("site_name", name)


def get_ready(ledger):
    """The slow part of the demo's set-up starts at once, while the person reads the page."""
    try:
        ledger.get_ready()
    except LedgerDown as e:
        print(f"{e} The first step of the demo tries again. {WITHOUT_NETWORK}", flush=True)
    except Exception:  # the first step will say it
        traceback.print_exc()


class Worker(threading.Thread):
    """Finishes open payments, at once and every 20 seconds."""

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
            except Exception:  # it goes on after any fault
                traceback.print_exc()
            self.event.wait(20)
            self.event.clear()


def free_ports(host, port):
    """The wanted port and the next one, or two free ones when another program uses one. Only the demo may move."""
    for wanted in (port, *range(port + 10, port + 500, 10)):
        try:
            for one in (wanted, wanted + 1):
                with socket.socket() as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the web server does
                    s.bind((host, one))
            return wanted
        except OSError:
            continue
    sys.exit("No free port on this computer.")


def check_pages(site, pages):
    """A company's pages must come from somewhere else than this server. Otherwise who takes over this server also
    decides what approvers see, and the keys of their pages are his."""
    server, page = urlsplit(site), urlsplit(pages)
    if page.scheme != "https" or not page.hostname or page.hostname == server.hostname:
        sys.exit(
            "BANKFILE_URL is the address of this server. Put the folder pages/ on another web address, at another host, and "
            "set BANKFILE_PAGES to it, such as https://pages.example.org. See server/README.md."
        )


def change_people(stores, command, *given):
    """A new password for someone, or a new person. The password is shown once."""
    password = secrets.token_urlsafe(9)
    if command == "password" and len(given) == 1:
        name, change = given[0].lower(), "UPDATE users SET password=? WHERE name=?"
        if not sum(store.run(change, hash_password(password), name).rowcount for store in stores):
            sys.exit("There is no such person.")
        print(f"New password for {name}: {password}")
    elif (
        command == "person"
        and len(given) == 2
        and given[0].isalnum()
        and given[1] in ("preparer", "approver", "colleague")
    ):
        name, role = given[0].lower(), given[1]
        if any(store.one("SELECT 1 FROM users WHERE name=?", name) for store in stores):
            sys.exit("There is a person with this name already.")
        for store in stores:
            store.run("INSERT INTO users(name, role, password) VALUES(?,?,?)", name, role, hash_password(password))
        print(f"{name} can sign in as {role} with this password: {password}")
    else:
        sys.exit(__doc__)


def start_demo(service, host, port):
    """Everything that only the guided demo needs. Returns the port it runs on."""
    if host not in ("127.0.0.1", "localhost"):
        sys.exit("The guided demo has no sign-in, so it runs only on this computer. Leave BANKFILE_HOST out.")
    if os.environ.get("BANKFILE_ASSET"):
        sys.exit("The guided demo makes its own test euro. Leave BANKFILE_ASSET out, or start without the demo.")
    try:
        service.ledger.check()
    except LedgerDown as e:
        sys.exit(f"Stellar's test network does not answer ({e}). {WITHOUT_NETWORK}")
    threading.Thread(target=get_ready, args=(service.ledger,), daemon=True).start()
    port = free_ports(host, port)
    url = f"http://localhost:{port}/#/demo"
    print(
        f"\nGuided demo: {url}\nIt opens in your browser. If not, open this address yourself. Stop with Ctrl+C.\n",
        flush=True,
    )
    if os.environ.get("BANKFILE_OPEN", "1") == "1":
        threading.Timer(1, webbrowser.open, [url]).start()
    return port


def start_both(folder):
    """Dollars and euros of one company, started together. What one account paid, the other one does not pay again."""
    if os.environ.get("BANKFILE_URL"):
        sys.exit("Behind a site name, start dollars and euros one by one, each with its own BANKFILE_URL.")
    host, port = os.environ.get("BANKFILE_HOST", "127.0.0.1"), int(os.environ["BANKFILE_PORT"])
    places = {"USDC": folder / "USDC", "EURC": folder / "EURC"}
    running = []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    try:
        for asset, other, at in (("USDC", "EURC", port), ("EURC", "USDC", port + 2)):
            own = {"BANKFILE_ASSET": asset, "BANKFILE_DATA": str(places[asset]), "BANKFILE_BESIDE": str(places[other])}
            own["BANKFILE_PORT"] = str(at)
            print(f"\n{asset}:", flush=True)
            running.append(subprocess.Popen([sys.executable, "-m", "bankfile"], env=os.environ | own))
            while running[-1].poll() is None and socket.socket().connect_ex((host, at)):
                time.sleep(0.1)  # one after the other, so that the passwords of the two do not mix
        for account in running:
            account.wait()
    finally:
        for account in running:
            account.terminate()


def main():
    demo = sys.argv[1:] in (["demo"], ["practice"])
    if sys.argv[1:] == ["practice"]:
        os.environ["BANKFILE_LEDGER"] = "practice"
    practice = os.environ.get("BANKFILE_LEDGER") == "practice" and not demo  # apart from real records and real keys
    os.environ.setdefault("BANKFILE_PORT", "4330" if practice else "4310")
    folder = Path(os.environ.get("BANKFILE_DATA", HERE / "data" / ("practice" if practice else "")))
    both = os.environ.get("BANKFILE_ASSET") == "both"
    os.umask(0o077)
    if sys.argv[1:2] in (["password"], ["person"]):
        places = [folder / "USDC", folder / "EURC"] if both else [folder]
        for place in places:
            place.mkdir(parents=True, exist_ok=True)
        return change_people([Store(place / "bankfile.db") for place in places], *sys.argv[1:])
    if both and not sys.argv[1:]:
        return start_both(folder)
    if demo:  # a fresh company every time, apart from any real data
        folder = folder / "demo" / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = Store(folder / "bankfile.db")
    service = Service(store, load_ledger(folder), load_company(folder), wait_seconds=75)
    if beside := os.environ.get("BANKFILE_BESIDE"):
        other = Path(beside)
        other.mkdir(mode=0o700, parents=True, exist_ok=True)
        service.judging.beside = [Store(other / "bankfile.db")]
    first_users(store, demo, service.judging.beside)
    worker = Worker(service)
    service.signing.pay_soon, service.send_waiting = worker.wake, service.batches.send_ready
    worker.start()
    host, port = os.environ.get("BANKFILE_HOST", "127.0.0.1"), int(os.environ["BANKFILE_PORT"])
    site = "" if demo else os.environ.get("BANKFILE_URL", "").rstrip("/")
    pages = "" if demo else os.environ.get("BANKFILE_PAGES", "").rstrip("/")
    if site:
        check_pages(site, pages)
    if demo:
        port = start_demo(service, host, port)
    pages = pages or f"http://localhost:{port}"  # on one computer: the pages at one port, this server at the next
    check_name(store, pages)
    if not demo:
        print(f"Bank file payments on {service.ledger.label}: {pages}/#/{site and f'?server={site}'}", flush=True)
    if not site:
        own = {"host": host, "port": port, "threads": 4, "ident": None}
        threading.Thread(target=serve, args=(create_pages(),), kwargs=own, daemon=True).start()
        port += 1
    app = create_app(service, pages=pages, demo=demo)
    serve(app, host=host, port=port, threads=8, ident=None)


if __name__ == "__main__":
    main()
