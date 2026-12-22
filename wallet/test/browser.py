"""A few WebDriver calls, including the virtual authenticator (a test device
built into Chromium; no real phone, finger or face is involved)."""

import json
import subprocess
import time
import urllib.error
import urllib.request


class Browser:
    def __init__(self, driver: str, chrome: str, profile: str, port: int, insecure_certs=False):
        self.base = f"http://127.0.0.1:{port}"
        self.process = subprocess.Popen([driver, f"--port={port}"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
        self._wait_for_driver()
        options = {"binary": chrome, "args": ["--headless=new", "--no-sandbox", "--disable-gpu", f"--user-data-dir={profile}"]}
        made = self._call("POST", "/session", {"capabilities": {"alwaysMatch": {
            "goog:chromeOptions": options, "acceptInsecureCerts": insecure_certs,
            "webauthn:virtualAuthenticators": True}}})
        self.base += f"/session/{made['sessionId']}"
        self._call("POST", "/timeouts", {"script": 150_000})
        self.version = made["capabilities"]["browserVersion"]

    def _wait_for_driver(self):
        for _ in range(50):
            try:
                return self._call("GET", "/status")
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("chromedriver did not start")

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"}, method=method)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            return json.load(opener.open(request, timeout=200))["value"]
        except urllib.error.HTTPError as error:
            raise RuntimeError(json.load(error)["value"]["message"][:300]) from None

    def add_device(self) -> str:
        return self._call("POST", "/webauthn/authenticator", {
            "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
            "hasUserVerification": True, "isUserConsenting": True, "isUserVerified": True})

    def remove_device(self, device):
        self._call("DELETE", f"/webauthn/authenticator/{device}")

    def passkeys(self, device) -> list:
        return self._call("GET", f"/webauthn/authenticator/{device}/credentials")

    def forget(self, device, passkey):
        """The device loses one passkey."""
        self._call("DELETE", f"/webauthn/authenticator/{device}/credentials/{passkey}")

    def set_finger(self, device, right: bool):
        self._call("POST", f"/webauthn/authenticator/{device}/uv", {"isUserVerified": right})

    def open(self, url):
        self._call("POST", "/url", {"url": "about:blank"})
        self._call("POST", "/url", {"url": url})

    def run(self, body: str, *args):
        """Runs an async function body in the page and returns its result."""
        script = ("const done = arguments[arguments.length-1]; const args = [...arguments].slice(0,-1);"
                  f"(async () => {{ {body} }})().then(v => done(v), e => done('ERROR ' + e.name + ': ' + e.message));")
        return self._call("POST", "/execute/async", {"script": script, "args": list(args)})

    def text(self, css) -> str:
        return self.run("return document.querySelector(args[0]).textContent", css)

    def type(self, css, value):
        self.run("document.querySelector(args[0]).value = args[1]", css, value)

    def click(self, css) -> float:
        """A real click on a visible button. Returns seconds until it finished."""
        found = self._call("POST", "/element", {"using": "css selector", "value": css})
        start = time.time()
        self._call("POST", f"/element/{next(iter(found.values()))}/click", {})
        self.wait("!document.querySelector('button').disabled")
        return round(time.time() - start, 1)

    def wait(self, condition, seconds=150):
        end = time.time() + seconds
        while time.time() < end:
            if self.run(f"return !!({condition})") is True:
                return
            time.sleep(0.1)
        raise RuntimeError(f"timed out: {condition}")

    def close(self):
        try:
            self._call("DELETE", "")
        finally:
            self.process.terminate()
