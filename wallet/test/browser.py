"""Chrome with a virtual authenticator: a test device built into Chromium. No real phone, finger or face is involved."""

import os
import time

from playwright.sync_api import sync_playwright


class Browser:
    def __init__(self, chrome):
        proxy = os.environ.get("HTTPS_PROXY")
        self._playwright = sync_playwright().start()
        self._chrome = self._playwright.chromium.launch(
            executable_path=chrome or None,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
            proxy={"server": proxy, "bypass": "localhost,.localhost,127.0.0.1"} if proxy else None,
        )
        self.version = self._chrome.version
        self.page = self._chrome.new_context().new_page()
        self.page.set_default_timeout(150_000)
        self._device = self.page.context.new_cdp_session(self.page)
        self._device.send("WebAuthn.enable")
        self._id = self._device.send(
            "WebAuthn.addVirtualAuthenticator",
            {
                "options": {
                    "protocol": "ctap2",
                    "transport": "internal",
                    "hasResidentKey": True,
                    "hasUserVerification": True,
                    "isUserVerified": True,
                    "automaticPresenceSimulation": True,
                }
            },
        )["authenticatorId"]
        self.sent = []  # every request body
        self.page.on("request", lambda r: self.sent.append(f"{r.url} {r.post_data or ''}"))

    def passkeys(self):
        found = self._device.send("WebAuthn.getCredentials", {"authenticatorId": self._id})["credentials"]
        return {p["credentialId"]: p for p in found}

    def forget(self, passkey):
        self._device.send("WebAuthn.removeCredential", {"authenticatorId": self._id, "credentialId": passkey})

    def give(self, passkey):
        self._device.send("WebAuthn.addCredential", {"authenticatorId": self._id, "credential": passkey})

    def open(self, url):
        self.page.goto("about:blank")
        self.page.goto(url)
        self.page.wait_for_selector("body[data-ready]")

    def text(self, css):
        return self.page.text_content(css)

    def type(self, css, value):
        self.page.fill(css, value)

    def click(self, css):
        """Presses a visible button. Returns the seconds until its work was finished."""
        start = time.time()
        self.page.click(css)
        while self.page.evaluate("document.querySelector('button').disabled"):
            self.page.wait_for_timeout(100)
        return round(time.time() - start, 1)

    def run(self, body, *args):
        """Runs an async function body in the page and returns its result."""
        return self.page.evaluate(f"(args) => (async () => {{ {body} }})()", list(args))

    def close(self):
        self._chrome.close()
        self._playwright.stop()
