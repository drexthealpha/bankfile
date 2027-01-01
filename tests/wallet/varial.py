"""The real Varial extension in Chromium, with a test wallet that is made on the spot and thrown away."""

import hashlib
import io
import os
import re
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

STORE = (  # where the browser itself gets it from: the maker's own signed package
    "https://clients2.google.com/service/update2/crx?response=redirect&prodversion=158.0&acceptformat=crx3"
    "&x=id%3Dbcacfldlkkdogcmkkibnjlakofdplcbk%26uc"
)
KNOWN = {"67ade74e525b5ced4f5e2189167e0aeab55df1902691efbc20721f401cce337c": "5.55.0"}
YES = (  # the wallet's own buttons: this site may know me, sign a request, sign a transaction
    "[data-testid=grant-access-connect-button], [data-testid=grant-access-connect-anyway-button],"
    " [data-testid=sign-auth-entry-approve-button], [data-testid=sign-transaction-sign]"
)
WORD = "only-for-tests-1A!"


def download(folder):
    """Unpacks the extension, unchanged, and says which version it is."""
    package = Path(folder) / "varial.crx"
    package.parent.mkdir(parents=True, exist_ok=True)
    if not package.exists():
        with urllib.request.urlopen(STORE, timeout=300) as answer:
            package.write_bytes(answer.read())
    data = package.read_bytes()
    found = hashlib.sha256(data).hexdigest()
    print(f"Varial {KNOWN.get(found, 'of a version that was not tried before')}, SHA-256 {found}")
    if data[:4] != b"Cr24":
        sys.exit("The store gave no extension.")
    start = 12 + struct.unpack("<I", data[8:12])[0]
    zipfile.ZipFile(io.BytesIO(data[start:])).extractall(Path(folder) / "varial")
    return Path(folder) / "varial"


class Person:
    """One browser with one wallet, as one approver has it."""

    def __init__(self, playwright, extension, folder):
        proxy = os.environ.get("HTTPS_PROXY")
        self.context = playwright.chromium.launch_persistent_context(
            folder,
            channel="chromium",
            args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            proxy={"server": proxy, "bypass": "localhost,127.0.0.1"} if proxy else None,
            viewport={"width": 1280, "height": 900},
        )
        self.context.set_default_timeout(60_000)
        self.opened = []  # every page so far: the wallet's next window can be there before the last press returns
        self.context.on("page", lambda page: self.opened.append(page))
        worker = self.context.service_workers or [self.context.wait_for_event("serviceworker")]
        self.home = worker[0].url.rsplit("/", 1)[0] + "/index.html#"
        self.warned = False  # a wallet that was never used says that its funds are insufficient
        self.shown = []  # what the wallet asked this person, word for word
        self._make_wallet()
        self.page = self.context.new_page()

    def _make_wallet(self):
        page = self.context.new_page()
        page.goto(self.home + "/account/welcome")
        page.click("text=Create new wallet")
        page.fill("[name=password]", WORD)
        page.fill("[name=confirmPassword]", WORD)
        page.check("[name=termsOfUse]", force=True)
        page.click("button[type=submit]")
        page.click("text=Do this later")
        page.wait_for_selector("text=You’re all set!")
        page.goto(self.home + "/manage-network/network-settings")
        page.locator("select").select_option(label="Test Net")
        page.wait_for_timeout(1500)
        page.close()

    def says_yes(self, press, times=1):
        """Presses something in the page, then the wallet's own button in each window that the wallet opens."""
        before = len(self.opened)
        press()
        for turn in range(times):
            for _ in range(600):
                if len(self.opened) > before + turn:
                    break
                self.page.wait_for_timeout(100)
            else:
                raise AssertionError(f"The wallet opened {turn} of {times} windows in a minute.")
            window = self.opened[before + turn]
            button, warned = window.locator(YES).first, window.get_by_text("Got it", exact=True)
            try:
                button.or_(warned).first.wait_for()
                window.wait_for_timeout(2000)  # the warning about funds comes a moment later
                if warned.count():
                    self.warned = True
                    warned.click()
                button.wait_for()
            except Exception as error:
                raise AssertionError(window.inner_text("body")) from error
            self.shown.append(" ".join(window.inner_text("body").split()))
            if os.environ.get("SHOT"):
                window.screenshot(path=f"{os.environ['SHOT']}-{len(self.shown)}.png")
            button.click()

    def sends(self, address, token, amount):
        """The wallet's own page to send money, as a person fills it in who copied the address."""
        page = self.context.new_page()
        money = page.get_by_text(re.compile(rf"^[1-9][\d,.]* {token}$")).first
        for _ in range(20):  # the wallet shows its older balance for some minutes
            page.goto(self.home + "/account")
            page.wait_for_timeout(8000)
            page.goto(self.home + "/account/sendPayment")
            page.wait_for_timeout(4000)
            if money.count():
                break
        money.click()
        page.locator("[data-testid=send-to-input]").fill(address)
        page.click("[data-testid=send-to-btn-continue]")
        page.fill("[data-testid=send-amount-amount-input]", amount)
        page.click("[data-testid=send-amount-btn-continue]")
        page.click("text=Confirm")
        page.wait_for_selector("text=Sent!")
        page.close()
