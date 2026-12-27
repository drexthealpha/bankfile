"""Two approvers sign with the real Varial extension, on Stellar's test network, in the real pages of the real server.

    server/.venv/bin/python tests/wallet/run.py FOLDER        about 5 minutes; FOLDER keeps the downloaded extension

Needs Playwright for Python with its Chromium, and internet. Nothing in the wallet is changed or replaced."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "server/tests")]
from helpers import STEEL, pain, sign
from playwright.sync_api import sync_playwright
from stellar_sdk import Keypair
from varial import Person, download

PORT = 4377
SITE = f"http://localhost:{PORT}"
rows = []


def check(name, ok, detail=""):
    rows.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def start(folder):
    """The server as a company starts it. Returns it and the first passwords."""
    settings = os.environ | {"BANKFILE_DATA": folder, "BANKFILE_PORT": str(PORT)}
    server = subprocess.Popen(
        [sys.executable, "-u", "-m", "bankfile"], cwd=ROOT / "server", env=settings, stdout=subprocess.PIPE, text=True
    )
    words = {}
    for line in server.stdout:
        if found := re.match(r"  (\w+) +(?:preparer|approver) +(\S+)", line):
            words[found[1]] = found[2]
        if "Bank file payments on" in line:
            return server, words


def ask(url, body):
    request = urllib.request.Request(SITE + url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as answer:
        return json.loads(answer.read())


def sign_in(page, name, word):
    page.goto(SITE + "/login")
    page.fill("[name=name]", name)
    page.fill("[name=password]", word)
    page.click("main button")
    page.wait_for_url(SITE + "/")


def signs(person, button):
    """Presses a button in the page, reads the page's own window, and signs with the wallet."""
    page = person.page
    page.click(button)
    page.wait_for_selector("#sign-yes")
    said = page.inner_text("#sign")
    with page.expect_navigation(timeout=120_000):
        person.says_yes(lambda: page.click("#sign-yes"))
    return said


def supplier_signs(link, key):
    """A supplier with an own test key, behind its private link."""
    token = link.rsplit("/", 1)[1]
    while True:
        asked = ask(f"/supplier/{token}/next", {"address": key.public_key})
        body = {"id": asked["id"], "address": key.public_key, "signature": base64.b64encode(sign(key, asked)).decode()}
        if ask(f"/supplier/{token}/signed", body)["result"] == "done":
            return


def play(ben, carla, ana, words, folder):
    steel = Keypair.random()
    for name, person in (("ben", ben), ("carla", carla)):
        sign_in(person.page, name, words[name])
        with person.page.expect_navigation():
            person.says_yes(lambda person=person: person.page.click("#use-wallet"), times=2)  # connect, then the text
        address = person.page.get_attribute("body", "data-address")
        check(f"{name} signs in with an own Varial wallet", "I approve payments" in person.shown[-1], address)
        check(f"no key of {name} is kept by the page", person.page.evaluate("localStorage.length") == 0)
    ben.page.reload()
    ben.page.click("text=Open the account")
    ben.page.wait_for_selector("text=Money in the account", timeout=300_000)
    sign_in(ana, "ana", words["ana"])
    file = Path(folder) / "week.xml"
    file.write_bytes(pain([(STEEL, "Steel Ltd", "1250.00", "INV-2026-0417")]))
    ana.set_input_files("[name=file]", file)
    ana.click("text=Upload and check")
    ben.page.goto(SITE + "/suppliers")
    ben.page.click("text=Make a private link")
    supplier_signs(ben.page.inner_text("#link"), steel)
    ben.page.goto(SITE + "/suppliers")
    signs(ben, "[data-sign=link]")
    check("Ben confirmed the supplier with Varial", "link_payee" in ben.shown[-1], ben.shown[-1][:300])
    ana.reload()
    ana.click("text=Send")
    for person in (ben, carla):
        person.page.goto(ana.url)
        said = signs(person, "[data-sign=approve]")
        check("the page showed the list before the wallet did", "1250.00" in said and "INV-2026-0417" in said)
        check("the wallet named the call", "approve" in person.shown[-1], person.shown[-1][:300])
    end = time.time() + 90
    while "see on ledger" not in ana.inner_text("main") and time.time() < end:
        time.sleep(2)
        ana.reload()
    check(
        "Steel Ltd is paid",
        "paid" in ana.inner_text("main").lower(),
        ana.locator("a[href*='/tx/']").first.get_attribute("href"),
    )


def main(keep):
    extension = download(keep)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        server, words = start(folder)
        try:
            ben, carla = (Person(playwright, extension, f"{folder}/{name}") for name in ("ben", "carla"))
            ana = playwright.chromium.launch().new_page()
            play(ben, carla, ana, words, folder)
        finally:
            server.terminate()
    print(f"{sum(rows)} of {len(rows)} passed")
    return sum(rows) != len(rows)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
