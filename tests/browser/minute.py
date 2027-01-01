"""Plays the first minute of the hosted page in Chromium, on Stellar's test network: one press, one payment that pays
you and five companies below you from your one contract, and a second payment that is refused. It changes nothing and needs no key.

python tests/browser/minute.py"""

import functools
import http.server
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SDK = "stellar-sdk-17.5.0.min.js"
BILL, GETS = "800", ["+200", "+300", "+100", "+150", "+50", "+200"]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def expect(what, holds, detail=""):
    print(f"{'ok  ' if holds else 'FAIL'}  {what}{'' if holds else f'  {detail}'}")
    if not holds:
        sys.exit(1)


def play(page):
    page.click("#lock-take")
    page.locator("#lock-answer", has_text="contract answered").wait_for()
    expect(
        "locked money cannot be taken out",
        "NotCovered" in page.inner_text("#lock-answer"),
        page.inner_text("#lock-answer"),
    )
    page.fill("#minute-amount", "0")
    page.click("#minute-go")
    expect("a bill of nothing is not sent", "less than a minute" in page.inner_text("#minute-state"))
    page.fill("#minute-amount", BILL)
    began = time.time()
    page.click("#minute-go")
    while (state := page.inner_text("#minute-state")).startswith("It takes") and time.time() - began < 150:
        time.sleep(0.5)
    expect("one press pays the chain", state.startswith("Done"), state)
    expect("in less than a minute", time.time() - began < 60, state)
    print(f"      {state}")
    got = [one.inner_text() for one in page.query_selector_all("#minute-paid output")]
    expect("the ledger shows what you and each of the five got", got == GETS, got)
    for link in page.query_selector_all("#minute-steps a"):
        print("     ", link.get_attribute("href"))
    steps = page.locator("#minute-steps li")
    before = steps.count()
    page.click("#minute-again")
    steps.nth(before).wait_for(timeout=30_000)
    said = steps.last.inner_text()
    expect("the same bill is refused", "AlreadyPaid" in said, said)


def main():
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / "pages" / SDK, folder)
        shutil.copy(ROOT / "online/minute.js", folder)
        scripts = "".join(f'<script defer src="./{name}"></script>' for name in (SDK, "minute.js"))
        page = (ROOT / "online/loading.html").read_text(encoding="utf-8")
        Path(folder, "index.html").write_text(f'<!doctype html><meta charset="utf-8">{scripts}{page}', encoding="utf-8")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.wait_for_selector("#minute-go:enabled")
            play(page)
            browser.close()
        server.shutdown()


if __name__ == "__main__":
    main()
