"""Nobody installs a wallet: three approvers and a supplier use a fingerprint, in the real pages of the real server, on
Stellar's test network. Then the same bill comes again, and a page at another address asks for a signature.

    server/.venv/bin/python tests/passkey/approvers.py        about 6 minutes
    server/.venv/bin/python tests/passkey/approvers.py key    the same on devices that have no fingerprint, face or lock

The fingerprint is Chromium's virtual authenticator, a test device. It stands in for a laptop or a phone."""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests/wallet"), str(ROOT / "server"), str(ROOT / "server/tests")]
from helpers import STEEL, pain
from playwright.sync_api import sync_playwright
from run import PORT, SITE, check, press, rows, sign_in, start

os.environ["BANKFILE_CHANGE_WAIT"] = "60"  # a company waits longer before a new approver counts
os.environ["BANKFILE_NO_BACKUP_LIMIT"] = "5000"  # so that a bill for both approvers needs no backup first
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
PLAIN = "key" in sys.argv
HOW = "Approve with this browser" if PLAIN else "Approve with my fingerprint"
FINGER = "Object.values(localStorage).map((v) => { try { return JSON.parse(v) } catch { return 0 } }).find((v) => v?.finger).finger"


def person(chrome):
    """A person with an own browser, and an own fingerprint unless the device has none."""
    page = chrome.new_context().new_page()
    page.set_default_timeout(120_000)
    if PLAIN:
        page.add_init_script("delete window.PublicKeyCredential")
        return page
    device = page.context.new_cdp_session(page)
    device.send("WebAuthn.enable")
    device.send("WebAuthn.addVirtualAuthenticator", {"options": DEVICE})
    return page


def send_bill(page, folder, message, number="INV-2026-0417", amount="1250.00"):
    file = Path(folder) / f"{message}.xml"
    file.write_bytes(pain([(STEEL, "Steel Ltd", amount, number)], msg=message))
    page.goto(f"{SITE}/#/home")
    page.reload()
    page.set_input_files("[name=file]", file)


def on(page, where, wanted):
    page.goto(f"{SITE}/#/{where}")
    page.reload()
    page.wait_for_selector(f"text={wanted}")


def signs(page, where, wanted, button):
    """Presses a button of the page, reads what is asked, and signs."""
    on(page, where, wanted)
    page.get_by_role("button", name=button, exact=True).last.click()
    press(page, "Sign")
    page.get_by_role("dialog").wait_for(state="detached")


def replace(chrome, words, folder, ana, ben, eli):
    """Carla's laptop is gone, and her fingerprint wallet with it. She takes a new one: no command, no new login."""
    carla = person(chrome)
    carla.goto(SITE)
    carla.fill("#name", "carla")
    carla.fill("#password", words["carla"])
    press(carla, "Sign in")
    carla.wait_for_selector("text=You approved in another browser before")
    press(carla, HOW)
    carla.wait_for_selector("text=The contract does not know you in this browser yet")
    signs(ben, "people", "carla", "Let in")
    signs(eli, "people", "carla joins", "Agree")
    time.sleep(65)
    signs(carla, "people", "must now sign", "Take part")
    check("two approvers let Carla in with a new key", True)
    signs(ben, "people", "Somebody who left", "Remove")
    signs(eli, "people", "Somebody who left leaves", "Agree")
    for _ in range(20):
        time.sleep(10)
        on(ben, "people", "Who works in BankFile")
        ben.wait_for_selector("text=Wallet")
        if gone := not ben.get_by_text("Somebody who left").count():
            break
    check("the lost key counts no more", gone)
    send_bill(ana, folder, "WEEK-3", "INV-2026-0533", "1100.00")
    ana.wait_for_selector("text=INV-2026-0533")
    for page in (ben, carla):
        on(page, "approve", "INV-2026-0533")
        press(page, "Approve")
        page.wait_for_selector("text=/You approved|Nothing to approve/")
    ana.wait_for_selector("text=See it on the ledger")
    link = ana.locator("a[href*='/tx/']").first.get_attribute("href")
    check("the next bill is paid with Carla's new key", True, link)


def play(chrome, words, folder):
    ana, dora, ben, carla, eli, steel = (person(chrome) for _ in range(6))
    for name, page in {"ana": ana, "dora": dora, "ben": ben, "carla": carla, "eli": eli}.items():
        sign_in(page, name, words[name])
    for page in (ben, carla):
        press(page, HOW)
        page.get_by_text("How do you approve?").wait_for(state="detached")
    ben.reload()
    ben.wait_for_selector("text=You need a third approver")
    press(eli, HOW)
    eli.get_by_text("How do you approve?").wait_for(state="detached")
    ben.reload()
    ben.wait_for_selector("text=Open the account")
    check(
        "the third approver came in from the page, and the reminder is gone",
        not ben.get_by_text("You need a third approver").count(),
    )
    press(ben, "Open the account")
    ben.wait_for_selector("text=Nothing to approve", timeout=300_000)
    check("three approvers opened the account, and nobody installed a thing", True)
    kept = ben.evaluate("JSON.stringify(localStorage)")
    check("no device here has a fingerprint", '\\"own\\"' in kept) if PLAIN else check(
        "the page keeps no key of the fingerprint wallet", '\\"finger\\"' in kept and '\\"own\\"' not in kept
    )

    dora.goto(f"{SITE}/#/orders")
    dora.reload()
    for field, said in {"supplier": "Steel Ltd", "amount": "2000", "contact": "office@steel.example"}.items():
        dora.fill(f"#{field}", said)
    press(dora, "Save the order")
    dora.wait_for_selector("text=Your orders")
    send_bill(ana, folder, "WEEK-1")
    ana.wait_for_selector("text=We have never paid this account")
    dora.reload()
    press(dora, "Yes, this order")
    steel.goto(dora.locator("#link").inner_text())
    if PLAIN:
        press(steel, "Make a wallet with a key")
        steel.fill("#end", steel.locator("text=/^S[A-Z2-7]{55}$/").inner_text()[-6:])
        press(steel, "I kept it. Pay me here")
        steel.wait_for_selector("text=Done. You are paid at your own wallet")
    else:
        press(steel, "Make my wallet")
        press(steel, "Pay me here")
        steel.wait_for_selector("text=Open this wallet again at")
    check("Steel Ltd said where it is paid", True)

    for page in (ben, eli):  # Carla lost her laptop: two of three are enough
        page.goto(f"{SITE}/#/approve")
        page.reload()
        page.wait_for_selector("text=INV-2026-0417")
        press(page, "Approve")
        page.wait_for_selector("text=/You approved|Nothing to approve/")
        check("one press approves", True)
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

    replace(chrome, words, folder, ana, ben, eli)

    if PLAIN:
        return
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
