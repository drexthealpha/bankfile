"""Nobody installs a wallet: two approvers and a supplier use a fingerprint, in the real pages of the real server, on
Stellar's test network. Then the same bill comes again, and a page at another address asks for a signature.

    server/.venv/bin/python tests/passkey/approvers.py        about 3 minutes

The fingerprint is Chromium's virtual authenticator, a test device. It stands in for a laptop or a phone."""

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "server/tests")]
from helpers import STEEL, pain
from playwright.sync_api import sync_playwright

PORT = 4397  # the pages; the server is at the next one
SITE = f"http://localhost:{PORT}"
DEVICE = {
    "protocol": "ctap2",
    "transport": "internal",
    "hasResidentKey": True,
    "hasUserVerification": True,
    "isUserVerified": True,
    "automaticPresenceSimulation": True,
}
SIGN = """async (id) => {
  const bytes = Uint8Array.from(atob(id.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  const allowCredentials = [{ type: "public-key", id: bytes }];
  try {
    await navigator.credentials.get({ publicKey: { challenge: new Uint8Array(32), rpId: "localhost", allowCredentials } });
    return "signed";
  } catch (why) { return why.name; }
}"""
FINGER = "Object.values(localStorage).map((v) => { try { return JSON.parse(v) } catch { return 0 } }).find((v) => v?.finger).finger"
rows = []


def check(name, ok, detail=""):
    rows.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def start(folder):
    """The server as a company starts it. Returns it and the first passwords."""
    settings = os.environ | {"BANKFILE_DATA": folder, "BANKFILE_PORT": str(PORT)}
    settings["BANKFILE_NO_BACKUP_LIMIT"] = "2000"  # so that a bill for both approvers needs no backup first
    server = subprocess.Popen(
        [sys.executable, "-u", "-m", "bankfile"], cwd=ROOT / "server", env=settings, stdout=subprocess.PIPE, text=True
    )
    words = {}
    for line in server.stdout:
        if found := re.match(r"  (\w+) +\w+ +(\S+)$", line):
            words[found[1]] = found[2]
        if "Bank file payments on" in line:
            time.sleep(1)
            return server, words


def person(chrome):
    """A person with an own browser and an own fingerprint."""
    page = chrome.new_context().new_page()
    page.set_default_timeout(120_000)
    device = page.context.new_cdp_session(page)
    device.send("WebAuthn.enable")
    device.send("WebAuthn.addVirtualAuthenticator", {"options": DEVICE})
    return page


def press(page, name):
    page.get_by_role("button", name=name, exact=True).first.click()


def sign_in(page, name, word):
    page.goto(SITE)
    page.fill("#name", name)
    page.fill("#password", word)
    press(page, "Sign in")
    page.wait_for_selector("text=Who takes part")


def send_bill(page, folder, message):
    file = Path(folder) / f"{message}.xml"
    file.write_bytes(pain([(STEEL, "Steel Ltd", "1250.00", "INV-2026-0417")], msg=message))
    page.goto(f"{SITE}/#/home")
    page.reload()
    page.set_input_files("[name=file]", file)


def play(chrome, words, folder):
    ana, dora, ben, carla, steel = (person(chrome) for _ in range(5))
    for name, page in {"ana": ana, "dora": dora, "ben": ben, "carla": carla}.items():
        sign_in(page, name, words[name])
    for page in (ben, carla):
        press(page, "Approve with my fingerprint")
        page.get_by_text("How do you approve?").wait_for(state="detached")
    ben.reload()
    ben.wait_for_selector("text=Have three approvers")
    press(ben, "Open the account")
    ben.wait_for_selector("text=Nothing to approve", timeout=300_000)
    check("Ben and Carla opened the account with their fingerprints", True)
    kept = ben.evaluate("JSON.stringify(localStorage)")
    check("the page keeps no key of the fingerprint wallet", '\\"finger\\"' in kept and '\\"own\\"' not in kept)

    dora.goto(f"{SITE}/#/orders")
    dora.reload()
    for field, said in {"supplier": "Steel Ltd", "amount": "2000", "contact": "office@steel.example"}.items():
        dora.fill(f"#{field}", said)
    press(dora, "Write it down")
    dora.wait_for_selector("text=Your orders")
    send_bill(ana, folder, "WEEK-1")
    ana.wait_for_selector("text=Nobody here has paid this account before")
    dora.reload()
    press(dora, "This one")
    steel.goto(dora.locator("#link").inner_text())
    press(steel, "Make my wallet")
    press(steel, "Pay me here")
    steel.wait_for_selector("text=Open this wallet again at")
    check("Steel Ltd said with a fingerprint where it is paid", True)

    for page in (ben, carla):
        page.goto(f"{SITE}/#/approve")
        page.reload()
        page.wait_for_selector("text=INV-2026-0417")
        press(page, "Approve")
        page.wait_for_selector("text=/You approved this|Nothing to approve/")
        check("one press and one fingerprint approve", True)
    ana.wait_for_selector("text=See it on the ledger")
    check("Steel Ltd is paid", True, ana.locator("a[href*='/tx/']").first.get_attribute("href"))

    send_bill(ana, folder, "WEEK-2")
    ana.wait_for_selector("text=This invoice was already paid once")
    check("the same bill a second time is held, and nothing is paid", not ana.locator("a[href*='/tx/']").count())

    finger = ben.evaluate(FINGER)["id"]
    said = ben.evaluate(SIGN, finger)
    check("the fingerprint signs on the company's own page", said == "signed", said)
    ben.goto(f"http://127.0.0.1:{PORT}/LICENSES.txt")  # the pages themselves lead back to the company's address
    said = ben.evaluate(SIGN, finger)
    check("a page at another address gets no signature", said in ("SecurityError", "NotAllowedError"), said)


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        server, words = start(folder)
        chrome = playwright.chromium.launch()
        try:
            play(chrome, words, folder)
        except Exception:
            for context in chrome.contexts:
                print("----", context.pages[0].url, context.pages[0].inner_text("body")[-1500:], sep="\n")
            raise
        finally:
            server.terminate()
    print(f"{sum(rows)} of {len(rows)} passed")
    return sum(rows) != len(rows)


if __name__ == "__main__":
    sys.exit(main())
