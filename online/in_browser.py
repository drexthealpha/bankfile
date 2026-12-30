"""BankFile's server without a network of its own: `worker.js` calls `answer` for each request of the pages.

A browser gives Python one thread, so what the server does side by side is done one after another here."""

import concurrent.futures
import hashlib
import json
import secrets
from pathlib import Path


class OneByOne:
    """Stands for a ThreadPoolExecutor."""

    def __init__(self, *_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def submit(self, work, *given, **named):
        done = concurrent.futures.Future()
        try:
            done.set_result(work(*given, **named))
        except Exception as e:
            done.set_exception(e)
        return done

    def map(self, work, *lists):
        return [work(*given) for given in zip(*lists, strict=False)]

    def shutdown(self, **_):
        pass


concurrent.futures.ThreadPoolExecutor = OneByOne
# Python in a browser has no scrypt. Nobody signs in here: each password is made by chance and shown to nobody.
hashlib.scrypt = lambda password, **_: hashlib.sha256(password).digest()

from bankfile import __main__ as start  # noqa: E402
from bankfile.demo import DEMO_COIN, DEMO_OPENING  # noqa: E402
from bankfile.demo.cheats import DemoLedger  # noqa: E402
from bankfile.ledger import LedgerDown  # noqa: E402
from bankfile.service import Problem, Service  # noqa: E402
from bankfile.store import Store  # noqa: E402
from bankfile.web import create_app  # noqa: E402

folder = Path("/tmp") / secrets.token_hex(4)
folder.mkdir()
own = DEMO_COIN, DEMO_OPENING
ledger = DemoLedger(folder, Path("/bankfile/contract/bankfile.wasm"), 300, 86_400, *own)
service = Service(Store(folder / "bankfile.db"), ledger, start.load_company(folder, demo=True), wait_seconds=75)
start.first_users(service.store, quiet=True)
page = create_app(service, demo=True).test_client()
waiting, shown = [], []
service.signing.pay_soon = lambda _batch=None: waiting.append(service.recover)
service.send_waiting = service.batches.send_ready


def answer(method, path, headers, body):
    got = page.open(
        path, method=method, headers=json.loads(headers), data=bytes(body.to_py()), base_url="http://localhost"
    )
    if path.endswith("demo/state") and not shown:  # the first page is on the screen before the test network is asked
        shown.append(waiting.append(lambda: start.get_ready(ledger)))
    return got.status_code, got.content_type, got.data


def after():
    while waiting:
        try:
            waiting.pop()()
        except (LedgerDown, Problem) as e:
            print(f"Will try again: {e}")
