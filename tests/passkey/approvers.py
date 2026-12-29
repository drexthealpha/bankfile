"""Nobody installs a wallet: three approvers and a supplier use a fingerprint, in the real pages of the real server, on
Stellar's test network. Then the same bill comes again, and a page at another address asks for a signature.

    server/.venv/bin/python tests/passkey/approvers.py        about 3 minutes

The fingerprint is Chromium's virtual authenticator, a test device. It stands in for a laptop or a phone."""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests/wallet"), str(ROOT / "server"), str(ROOT / "server/tests")]
from helpers import STEEL, pain
from playwright.sync_api import sync_playwright
from run import PORT, SITE, check, press, rows, sign_in, start

os.environ["BANKFILE_NO_BACKUP_LIMIT"] = "2000"  # so that a bill for both approvers needs no backup first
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


def person(chrome):
    """A person with an own browser and an own fingerprint."""
    page = chrome.new_context().new_page()
    page.set_default_timeout(120_000)
    device = page.context.new_cdp_session(page)
    device.send("WebAuthn.enable")
    device.send("WebAuthn.addVirtualAuthenticator", {"options": DEVICE})
    return page


def send_bill(page, folder, message):
    file = Path(folder) / f"{message}.xml"
    file.write_bytes(pain([(STEEL, "Steel Ltd", "1250.00", "INV-2026-0417")], msg=message))
    page.goto(f"{SITE}/#/home")
    page.reload()
    page.set_input_files("[name=file]", file)


def play(chrome, words, folder):
    ana, dora, ben, carla, eli, steel = (person(chrome) for _ in range(6))
    for name, page in {"ana": ana, "dora": dora, "ben": ben, "carla": carla, "eli": eli}.items():
        sign_in(page, name, words[name])
    for page in (ben, carla):
        press(page, "Approve with my fingerprint")
        page.get_by_text("How do you approve?").wait_for(state="detached")
    ben.reload()
    ben.wait_for_selector("text=Have three approvers")
    press(eli, "Approve with my fingerprint")
    eli.get_by_text("How do you approve?").wait_for(state="detached")
    ben.reload()
    ben.wait_for_selector("text=Open the account")
    check(
        "the third approver came in from the page, and the reminder is gone",
        not ben.get_by_text("Have three approvers").count(),
    )
    press(ben, "Open the account")
    ben.wait_for_selector("text=Nothing to approve", timeout=300_000)
    check("three approvers with fingerprints opened the account", True)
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

    for page in (ben, eli):  # Carla lost her laptop: two of three are enough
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

    # The server hides it and only respells the number: any approver's browser still finds it, by asking the contract.
    company = json.loads((Path(folder) / "company.json").read_text())
    contract = json.loads((Path(folder) / "stellar.json").read_text())["contract"]
    lines = [{"account": STEEL, "invoices": [number]} for number in ("RG-2026/417", "0417/26", "INV-2026/0500")]
    found = dora.evaluate("(given) => BankfileCheck.paidSpellings(...given)", [contract, company, lines])
    check("a new browser finds the paid bill under another spelling on the ledger", set(found) == {"0", "1"}, found)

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
