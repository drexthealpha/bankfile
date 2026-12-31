"""Start the server: python -m bankfile
Guided demo, one person plays everyone: python -m bankfile demo
The same without a network: python -m bankfile practice
A new password, or a new person: python -m bankfile password NAME [preparer|approver|colleague]"""

from __future__ import annotations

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
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from waitress import serve

from . import rules
from .demo import DEMO_COIN, DEMO_OPENING
from .demo.steps import WITHOUT_NETWORK
from .ledger import LedgerDown
from .service import Company, Problem, Service
from .store import Store
from .web import create_app, create_pages, new_password

if TYPE_CHECKING:
    from .ledger import Ledger

HERE = Path(__file__).resolve().parent.parent
FIRST_USERS = {"preparer": ("ana",), "approver": ("ben", "carla", "eli"), "colleague": ("dora",)}


def load_company(folder: Path, demo: bool = False) -> Company:
    """The company file holds the secret salt. If it is lost, old invoices look new, so back it up."""
    path = folder / "company.json"
    if not path.exists():
        currency = {"": "USD" if demo else "EUR", "EURC": "EUR", "USDC": "USD"}.get(
            os.environ.get("BANKFILE_ASSET", "")
        )
        account = rules.normal_account(os.environ.get("BANKFILE_ACCOUNT", "NL91ABNA0417164300"))
        limit = rules.to_cents(os.environ.get("BANKFILE_LIMIT", "1000.00"))
        if not rules.iban_ok(account) or limit is None:
            sys.exit("BANKFILE_ACCOUNT must be an IBAN, and BANKFILE_LIMIT an amount such as 1000.00.")
        if not currency:
            sys.exit("BANKFILE_ASSET must be USDC, EURC or both. Without it the account holds our own test euro.")
        values = {
            "id": secrets.token_hex(8),
            "name": os.environ.get("BANKFILE_COMPANY", "Demo Importer" if demo else "Demo Company"),
            "account": account,
            "currency": currency,
            "limit_cents": limit,
            "salt": secrets.token_hex(32),
        }
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(values, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
    values = json.loads(path.read_text())
    return Company(**values | {"salt": bytes.fromhex(values["salt"])})


def load_ledger(folder: Path, demo: bool = False) -> Any:
    asset = os.environ.get("BANKFILE_ASSET", "")
    kind, wait = os.environ.get("BANKFILE_LEDGER", "testnet"), int(os.environ.get("BANKFILE_CHANGE_WAIT", "300"))
    window = int(os.environ.get("BANKFILE_LIMIT_HOURS", "24")) * 3600
    if kind == "practice":
        from .ledger.practice import PracticeLedger

        if asset:
            sys.exit("The practice ledger holds only its own test euro. Leave BANKFILE_ASSET out.")

        own: dict[str, Any] = {"coin": DEMO_COIN, "opening": DEMO_OPENING} if demo else {}
        return PracticeLedger(folder / "practice-ledger.db", wait, window, **own)
    if kind != "testnet":
        sys.exit("BANKFILE_LEDGER must be testnet or practice.")
    from .demo.cheats import DemoLedger
    from .ledger.soroban import SorobanLedger

    return (DemoLedger if demo else SorobanLedger)(
        folder,
        Path(os.environ.get("BANKFILE_WASM", HERE.parent / "contract" / "wasm" / "bankfile.wasm")),
        wait,
        window,
        *((DEMO_COIN, DEMO_OPENING) if demo else (asset,)),
    )


def first_users(store: Store, quiet: bool = False, beside: Iterable = ()) -> None:
    if store.one("SELECT 1 FROM users"):
        return
    if known := [user for other in beside for user in other.all("SELECT name, role, password FROM users")]:
        store.db.executemany("INSERT INTO users(name, role, password) VALUES(:name,:role,:password)", map(dict, known))
        print("The same people sign in here with the same passwords.")
        return
    if not quiet:
        print("\nFirst start. These people can sign in. Write the passwords down, they are shown once:")
    for role, names in FIRST_USERS.items():
        for name in names:
            password = new_password([store], name, role)
            if not quiet:
                print(f"  {name:6} {role:9} {password}")
    print()


def get_ready(ledger: Ledger) -> None:
    """The slow part of the demo's set-up starts at once, while the person reads the page."""
    try:
        ledger.get_ready()
    except LedgerDown as e:
        print(f"{e} The first step of the demo tries again. {WITHOUT_NETWORK}", flush=True)
    except Exception:  # the first step will say it
        traceback.print_exc()


class Worker(threading.Thread):
    """Finishes open payments, at once and every 20 seconds."""

    def __init__(self, service: Service) -> None:
        super().__init__(daemon=True)
        self.service, self.event = service, threading.Event()

    def wake(self, _batch_id: int | None = None) -> None:
        self.event.set()

    def run(self) -> None:
        while True:
            try:
                self.service.recover()
            except (LedgerDown, Problem) as e:
                print(f"Will try again: {e}", flush=True)
            except Exception:  # it goes on after any fault
                traceback.print_exc()
            self.event.wait(20)
            self.event.clear()


def free_ports(host: str, port: int) -> Any:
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


def check_pages(site: str, pages: str) -> None:
    """A company's pages must come from somewhere else than this server. Otherwise who takes over this server also
    decides what approvers see, and the keys of their pages are his."""
    server, page = urlsplit(site), urlsplit(pages)
    if page.scheme != "https" or not page.hostname or page.hostname == server.hostname:
        sys.exit(
            "BANKFILE_URL is the address of this server. Put the folder pages/ on another web address, at another host, and "
            "set BANKFILE_PAGES to it, such as https://pages.example.org. See server/README.md."
        )


def start_demo(service: Service, host: str, port: int) -> Any:
    """Everything that only the guided demo needs. Returns the port it runs on."""
    if host not in ("127.0.0.1", "localhost"):
        sys.exit("The guided demo has no sign-in, so it runs only on this computer. Leave BANKFILE_HOST out.")
    if os.environ.get("BANKFILE_ASSET"):
        sys.exit(
            "The guided demo makes its own test dollar. Leave BANKFILE_ASSET out, or run ./start.sh server."
            " See server/README.md."
        )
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


def start_both(folder: Path) -> None:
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


def main() -> None:
    demo = sys.argv[1:] in (["demo"], ["practice"])
    if sys.argv[1:] == ["practice"]:
        os.environ["BANKFILE_LEDGER"] = "practice"
    practice = os.environ.get("BANKFILE_LEDGER") == "practice" and not demo  # apart from real records and real keys
    os.environ.setdefault("BANKFILE_PORT", "4330" if practice else "4310")
    folder = Path(os.environ.get("BANKFILE_DATA", HERE / "data" / ("practice" if practice else "")))
    both = os.environ.get("BANKFILE_ASSET") == "both"
    os.umask(0o077)
    if sys.argv[1:2] == ["password"] and len(sys.argv) > 2:
        places = [folder / "USDC", folder / "EURC"] if both else [folder]
        for place in places:
            place.mkdir(parents=True, exist_ok=True)
        try:
            words = new_password([Store(place / "bankfile.db") for place in places], *map(str.lower, sys.argv[2:4]))
        except Problem as e:
            sys.exit(str(e))
        return print(f"New password for {sys.argv[2].lower()}: {words}")
    if both and not sys.argv[1:]:
        return start_both(folder)
    if demo:  # a fresh company every time, apart from any real data
        folder = folder / "demo" / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = Store(folder / "bankfile.db")
    service = Service(store, load_ledger(folder, demo), load_company(folder, demo), wait_seconds=75)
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
