"""Plays the guided demo and every normal page in Chromium, in practice mode: no network and no money. About a minute.

    server/.venv/bin/python tests/browser/run.py [FOLDER for pictures]

It fails on an error in the console, on a page that is wider than the screen, on a step that does not end, and on
words that a person in accounts would have to ask about."""

import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "server/tests")]
import helpers  # noqa: E402

PORT = 4387
STEEL = "6200000000000000123"
SITE = f"http://localhost:{PORT}"
CHEATS = (
    "Sign on a thief's page",
    "Pay an invoice again",
    "Change an amount",
    "Let a thief in",
    "Pay with one bill twice",
    "Approve twice",
)
PAGES = {
    "ana": ("home", "file/1", "file/2", "orders", "suppliers", "statements", "people", "log"),
    "ben": ("approve", "home", "file/1", "orders", "suppliers", "people"),
    "dora": ("orders", "people"),
}

# A label may only be one of these, and a page may not use a word that needs an expert.
LABELS = {"Ready", "On hold", "Refused", "Waits for approval", "Being paid", "Paid", "Signed in", "Not signed in yet"}
LABELS |= {
    "Can sign",
    "Cannot sign yet",
    "Link made",
    "Can be paid",
    "Waiting for their reply",
    "No order confirmed",
}
EXPERT = re.compile(
    r"\b(worst.case|likelihood|probabilit\w+|confidence|threshold|anomal\w+|outlier|payload|endpoint|undefined|NaN|"
    r"null|exception|timeout|nonce|hash|ABI|XDR|RPC|contract id|\d+ ?%)",
    re.I,
)


# A name out of the program, such as NotVouched. Names of products are written like that too.
CODE_NAME = re.compile(r"(?<![\w/.-])(?!BankFile|QuickBooks)[A-Z][a-z]+(?:[A-Z][a-z]+)+(?![\w/-])")


def unclear(page):
    """The texts that a reader would have to ask about: unlisted labels, expert words, sentences of over 30 words."""
    states = page.locator("span[data-variant]").all_inner_texts()
    text = page.locator("body").inner_text()
    long = [s for s in re.split(r"(?<=[.!?:])\s|\n", text) if len(s.split()) > 30]
    return [f"label {s!r}" for s in states if s.strip() not in LABELS] + [
        *(
            f"word {m[0]!r} in {text[max(0, m.start() - 40) : m.end() + 20]!r}"
            for m in [*EXPERT.finditer(text), *CODE_NAME.finditer(text)]
        ),
        *(f"long sentence {s!r}" for s in long),
    ]


def pain(*bills, **what):
    """A payment file in dollars. The demo's supplier in Singapore has a plain account number."""
    plain = b"<Othr><Id>%s</Id></Othr>" % STEEL.encode()
    file = helpers.pain(*bills, **what).replace(b'Ccy="EUR"', b'Ccy="USD"')
    return file.replace(b"<IBAN>%s</IBAN>" % STEEL.encode(), plain)


def settle(page):
    """Until nothing on the page is at work."""
    page.locator("[aria-busy], button [role=status]").first.wait_for(state="detached", timeout=60_000)
    if problem := page.locator("[role=alert].text-destructive").all_inner_texts():
        raise AssertionError(problem)


def demo(page):
    """Presses what the demo offers until its end. Returns how often it had to press."""
    page.goto(SITE)
    page.get_by_role("button", name="Set it up for me, and stop at the chain").click()
    page.locator("ol [data-slot=card]", has_text="One bill pays three companies in a row").wait_for(timeout=30_000)
    page.wait_for_timeout(1500)  # it stopped: the button of this step is not pressed
    assert page.get_by_label("Done").count() == 6
    page.get_by_role("button", name="Ben and Carla let Steel Ltd use up to 1000.00").wait_for()
    presses, waits, broken = 1, 0, False
    while not page.locator("text=Now cheat").count():
        waits = max(waits, page.locator("text=Approved, waits for its day").count())
        button = page.locator("ol [data-slot=card-footer] button").first
        if (
            not broken and "both pay with it" in button.inner_text()
        ):  # the first try stops halfway: a second press goes on
            page.route("**/api/supplier/*/bill", lambda route: route.fulfill(json={}), times=1)
            button.click()
            page.locator("[role=alert].text-destructive").wait_for()
            broken = True
        button.click()
        page.wait_for_timeout(150)
        settle(page)
        presses += 1
        if (sign := page.get_by_role("button", name="Sign", exact=True)).count():
            sign.click()
            sign.wait_for(state="detached")
            settle(page)
            presses += 1
    assert broken, "the step that a second press must repeat was not found"
    assert waits == 2, "two approved bills with a later day do not say so"
    for name in (*CHEATS, "Approve twice"):  # the last one once more: the results before it must stay
        page.get_by_role("button", name=name, exact=True).click()
        page.wait_for_timeout(150)
        settle(page)
        if (sign := page.get_by_role("button", name="Sign", exact=True)).count():
            sign.click()
            sign.wait_for(state="detached")
        settle(page)
        page.locator("text=Now cheat").wait_for()
    page.locator("text=/Refused: no money/").nth(5).wait_for()
    return presses


def known_suppliers(page):
    """A company brings its own list in once. Then come the bills: two new suppliers get their links with one press, and
    another account of a supplier who is paid already needs no link."""

    def go(who, place):
        page.goto(f"{SITE}/#/demo")
        page.get_by_role("button", name=f"As {who}").click()
        page.wait_for_selector("nav")
        page.goto(f"{SITE}/#/{place}")
        page.wait_for_timeout(250)
        settle(page)

    def press(name):
        page.get_by_role("button", name=name).first.click()
        page.wait_for_timeout(150)
        settle(page)

    go("Dora", "orders")
    page.locator("#several").fill(
        "Van Dam BV\tpay@vandam.example\t900.00\n0612345678;J. Smit;250,00\nSteel Limited\toffice@steel.example\t500.00"
    )
    press("Save all orders")
    export = 'Order,Vendor,Vendor Email,Order Date,Total\r\nP00007,"Bolt, Nut & Co",pay@bolt.example,2026-12-01,"1,250.00"\r\n'
    page.locator("#orders").set_input_files({"name": "orders.csv", "mimeType": "text/csv", "buffer": export.encode()})
    page.wait_for_timeout(250)
    press("Save all orders")  # the file as an accounting program writes it
    page.locator("text=Bolt, Nut & Co").first.wait_for()
    assert "Bolt, Nut & Co\tup to 1250.00\tpay@bolt.example" in page.locator("main").inner_text()
    page.locator("#several").fill("Van Dam BV\tpay@vandam.example\t900.00\nNew BV\toffice@new.example\t50.00")
    press("Save all orders")  # the list again, one row longer
    page.locator("text=office@new.example").first.wait_for()
    assert page.locator("text=pay@vandam.example").count() == 1, "the same order was written down twice"
    go("Ana", "home")
    bills = [
        ("GB82WEST12345698765432", "Van Dam BV", "120.00", "VD-1"),
        ("BE85735556927306", "J. Smit", "80.00", "S-1"),
        ("FR1420041010050500013M02606", "Steel Limited", "60.50", "INV-9001"),
    ]
    page.locator("input[type=file]").set_input_files(
        {"name": "known.xml", "mimeType": "text/xml", "buffer": pain(bills, msg="KNOWN")}
    )
    page.wait_for_timeout(250)
    settle(page)
    go("Dora", "orders")
    press("Make 2 links")
    page.locator("text=2 links to send").wait_for()
    bill = page.locator("[data-slot=card]").filter(has_text="FR1420041010050500013M02606")
    bill.get_by_role("button", name="Yes, and pay the same wallet as before").click()
    page.wait_for_timeout(150)
    settle(page)
    go("Ana", "suppliers")
    page.locator("text=6200000000000000123, FR1420041010050500013M02606").wait_for(timeout=5_000)  # one supplier

    def order(name):
        for field, text in (("supplier", name), ("amount", "500.00"), ("contact", f"{name.split()[0]}@quick.example")):
            page.locator(f"[name={field}]").fill(text)
        press("Save the order")

    # The supplier list as an accounting program writes it, without amounts: every private link is there before any bill.
    go("Dora", "orders")
    export = '"*ContactName","EmailAddress","City","BankAccountName","BankAccountNumber"\r\n'
    export += '"Pine, Ltd",pay@pine.example,Oslo,Pine,NO93 8601 1117 947\r\nElm AG,pay@elm.example,Bern,Elm,CH93 0076 2011 6238 5295 7\r\n'
    page.locator("#orders").set_input_files({"name": "list.csv", "mimeType": "text/csv", "buffer": export.encode()})
    page.wait_for_timeout(250)
    press("Save all orders")
    for contact in ("pay@pine.example", "pay@elm.example"):
        card = page.locator("[data-slot=card]").filter(has_text=f"Send this to {contact}")
        assert "#/supplier/" in card.locator("#link").inner_text()
    assert "no highest amount" in page.locator("main").inner_text()
    print("a supplier list without amounts gave every supplier its private link")

    # An order with the bank account: the private link is there before any bill.
    go("Dora", "orders")
    page.locator("[name=account]").fill("se45 5000 0000 0583 9825 7466")
    order("Nordic AB")
    card = page.locator("[data-slot=card]").filter(has_text="Send this to Nordic@quick.example")
    assert "#/supplier/" in card.locator("#link").inner_text()
    print("an order with the bank account had its private link at once")

    # A hacked server hides that an order was written after the bill came. Dora's own page saw both, and says so.
    go("Dora", "orders")
    order("Older BV")
    go("Ana", "home")
    late = [("AT611904300234573201", "Quick BV", "70.00", "Q-1")]
    page.locator("input[type=file]").set_input_files(
        {"name": "late.xml", "mimeType": "text/xml", "buffer": pain(late, msg="LATE")}
    )
    page.wait_for_timeout(250)
    settle(page)
    go("Dora", "orders")
    order("Quick BV")

    def lie(route):
        answer = route.fetch()
        said = answer.json()
        for one in said.get("mine", []):
            one["late"] = []
        route.fulfill(response=answer, json=said)

    page.route("**/api/orders", lambda route: lie(route) if route.request.method == "GET" else route.continue_())
    page.reload()
    settle(page)
    bill = page.locator("[data-slot=card]").filter(has_text="AT611904300234573201")
    asked = bill.locator("tr").filter(has_text="Quick BV").get_by_role("button").inner_text()
    assert asked == "Yes, and we paid an earlier bill of theirs at our bank", asked
    page.unroute("**/api/orders")
    print("the page saw that an order was written after the bill, although the server hid it")


def orders(page):
    """The page Orders beside a clerk who hands in a file: what it shows, and what it leaves out."""

    def go(who, place, page):
        page.goto(f"{SITE}/#/demo")
        page.get_by_role("button", name=f"As {who}").click()
        page.wait_for_selector("nav")
        page.goto(f"{SITE}/#/{place}")
        page.wait_for_timeout(250)
        settle(page)

    def card(account):
        return page.locator("[data-slot=card]").filter(has_text=f"at account {account}")

    go("Dora", "orders", page)
    for field, text in (("supplier", "Oak BV"), ("amount", "1.500,00"), ("contact", "oak@oak.example")):
        page.locator(f"[name={field}]").fill(text)
    page.get_by_role("button", name="Save the order").click()
    page.locator("tr", has_text="oak@oak.example").filter(has_text="1500.00").wait_for(timeout=5_000)
    real, false, other = "DE77100100100123456789", "LT576010100123456789", "NL39RABO0300065264"
    bills = [(real, "Oak BV", "50.00", "O-1"), (false, "Oak BV", "60.00", "O-2"), (other, "Steel Ltd", "70.00", "S-70")]
    clerk = page.context.new_page()
    go("Ana", "home", clerk)
    clerk.locator("input[type=file]").set_input_files(
        {"name": "oak.xml", "mimeType": "text/xml", "buffer": pain(bills, msg="OAK")}
    )
    clerk.locator("text=O-2").wait_for()
    clerk.close()
    card(real).wait_for(timeout=25_000)  # it shows by itself
    assert not page.locator("text=/Make \\d links/").count(), "one order cannot be for two bills"
    assert not page.locator("text=does not count").count()
    card(other).get_by_role(
        "button", name="Yes, and pay the same wallet as before"
    ).wait_for()  # its order was used before
    card(real).locator("tr").filter(has_text="Oak BV").get_by_role("button", name="Yes, this order").click()
    link = page.locator("#link").filter(has_text="#/supplier/").first
    page.locator("text=Send this to oak@oak.example").wait_for()
    first = link.inner_text()
    assert not card(real).count(), "a supplier who has a link is not asked about again"
    assert not page.locator("text=Send this to office@steel.example").count(), "that link was used"
    page.get_by_role("button", name="Make a new link").first.click()
    settle(page)
    assert link.inner_text() != first
    print("the page Orders showed each bill once, with only what Dora can say about it")


def lists(page):
    """A CSV as an office program saves it: no currency column, decimal commas, letters that are not UTF-8."""
    page.goto(f"{SITE}/#/demo")
    page.get_by_role("button", name="As Ana").click()
    page.wait_for_selector("nav")
    rows = (
        "Lieferant;Kontonummer;Rechnungsnummer;Betrag\nSteel Ltd;6200000000000000123;L-1;1.250,00\nMüller;DE00;L-2;5,00"
    )
    page.locator("input[type=file]").set_input_files(
        {"name": "week.csv", "mimeType": "text/csv", "buffer": rows.encode("cp1252")}
    )
    page.get_by_role("button", name="That is right").click(timeout=5_000)
    page.locator("text=1250.00").first.wait_for(timeout=5_000)
    print("a file was handed in with no press, a CSV read after one")


def approvers(page):
    """What waits for an approver stands on the page Approve, with a warning when a bill is above its order."""
    bills = [(STEEL, "Steel Ltd", "715.00", "INV-9500"), (STEEL, "Steel Ltd", "9.00", "inv 0417")]

    def go(who, place):
        page.goto(f"{SITE}/#/demo")
        page.get_by_role("button", name=f"As {who}").click()
        page.wait_for_selector("nav")
        page.goto(f"{SITE}/#/{place}")
        page.wait_for_timeout(250)
        settle(page)

    go("Ana", "file/1")
    page.locator("text=USD 1400.00 of this file is due later").wait_for(timeout=5_000)

    go("Ana", "home")
    page.locator("input[type=file]").set_input_files(
        {"name": "big.xml", "mimeType": "text/xml", "buffer": pain(bills, msg="BIG")}
    )
    page.locator("text=INV-9500").wait_for()
    go("Ben", "approve")
    page.locator("text=This is more").wait_for(timeout=5_000)
    page.locator("[role=alert]", has_text="1 on hold in big.xml").get_by_role("link").click()
    page.get_by_role("button", name="Release it").first.wait_for()
    assert not page.locator("text=such as rent").count(), "this doubt is about a number, not about an amount"
    page.go_back()
    page.locator("[data-slot=card]", has_text="715.00").get_by_role("button", name="Approve", exact=True).click()
    page.locator("text=You approved USD 715.00").wait_for(timeout=5_000)
    print("the page Approve named everything that waits for an approver")
    go("Ana", "statements")
    page.locator("text=INV-9500").wait_for(timeout=25_000)
    with page.expect_download(timeout=5_000) as made:
        page.get_by_role("button", name="Make the statement").click()
    assert made.value.suggested_filename.endswith("camt.053.xml")
    print("one press made the statement and saved it")

    def empty(route):
        answer = route.fetch()
        route.fulfill(response=answer, json=answer.json() | {"balance": 0})

    page.route("**/api/home", empty)
    page.goto(f"{SITE}/#/home")
    page.locator("text=The account is empty").wait_for(timeout=25_000)
    page.get_by_role("link", name="the payment page").click()
    page.locator("text=Copy the address").wait_for()
    page.unroute("**/api/home")


COUNT = """if (!window.did) { window.did = { presses: 0, fields: new Set() }
  addEventListener('click', (e) => { if (e.target.closest('button')) did.presses += 1 }, true)
  addEventListener('input', (e) => did.fields.add(e.target), true) }"""
DID = "[did.presses, did.fields.size]"


def pays_on(page, own, other):
    """Ore Ltd pays Mine Co once more, on its own page behind the link."""
    page.goto(f"{SITE}/{own}")
    page.wait_for_selector("text=200.00 USD is set aside for you")
    page.evaluate(COUNT)
    page.get_by_label("Your supplier's address on Stellar").fill(other.split("/")[-1])
    page.get_by_label("How much you owe it").fill("50.00")
    page.get_by_role("button", name="Pay with this bill").click()
    page.locator("text=You paid with 50.00 USD of it").wait_for(timeout=5_000)
    assert page.evaluate(DID) == [1, 2], "docs/is-it-for-you.md says one press and two fields"
    page.get_by_role("link", name="what it sees").click()
    page.wait_for_selector("text=350.00 USD is set aside for you")
    print("a company paid on with its part of a bill, on its own page")


def makes_a_wallet(page, own):
    """Ore Ltd pays a company that has no wallet. It sends a link, the company makes one, and the address comes back."""
    page.goto(f"{SITE}/{own}")
    page.get_by_role("button", name="My supplier has no wallet").click()
    link = page.locator("[data-wallet-link]").inner_text()
    there = page.context.browser.new_context().new_page()  # another company, in its own browser
    there.goto(link)
    there.evaluate(COUNT)
    there.get_by_role("button", name="Make a wallet with a key").click()
    there.fill("#end", there.locator("text=/^S[A-Z2-7]{55}$/").inner_text()[-6:])
    there.get_by_role("button", name="I kept it. Pay me here").click()
    there.wait_for_selector("text=Your wallet is ready")
    assert there.evaluate(DID) == [2, 1], "docs/is-it-for-you.md says two presses and one field"
    page.wait_for_selector("text=Your supplier made a wallet")
    address = page.get_by_label("Your supplier's address on Stellar").input_value()
    assert address in there.locator("main").inner_text()
    page.get_by_label("How much you owe it").fill("50.00")
    page.get_by_role("button", name="Pay with this bill").click()
    page.locator("text=You paid with 50.00 USD of it").wait_for(timeout=5_000)
    there.reload()
    there.wait_for_selector("text=50.00 USD is set aside for you")
    there.get_by_label("How much you owe it").wait_for()  # it can pay on, with the key that this page kept
    there.context.close()
    print("a company without a wallet made one behind the link, and was paid there")


def main(folder=""):
    faults, seen = [], 0
    with tempfile.TemporaryDirectory() as data, sync_playwright() as playwright:
        settings = os.environ | {"BANKFILE_DATA": data, "BANKFILE_PORT": str(PORT), "BANKFILE_OPEN": "0"}
        command = [sys.executable, "-u", "-m", "bankfile", "practice"]
        server = subprocess.Popen(command, cwd=ROOT / "server", env=settings, stdout=subprocess.PIPE, text=True)
        next(line for line in server.stdout if "It opens in your browser" in line)
        time.sleep(1)
        chrome = playwright.chromium.launch()
        try:
            for width, scheme in ((1440, "light"), (390, "dark"), (1440, "dark"), (390, "light")):
                page = chrome.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme).new_page()
                page.on("pageerror", lambda e: faults.append(str(e)))
                page.on("console", lambda m: m.type == "error" and faults.append(m.text))

                def look(name, page=page, width=width, scheme=scheme):
                    nonlocal seen
                    seen += 1
                    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                        faults.append(f"{name} is wider than {width}")
                    faults.extend(f"{name}: {found}" for found in unclear(page))
                    if folder:
                        page.screenshot(path=f"{folder}/{name.replace('/', '-')}-{width}-{scheme}.png", full_page=True)

                if not seen:
                    print("the demo ended after", demo(page), "presses, and refused every cheat")
                    look("demo")
                    part = page.get_by_text("What Ore Ltd sees").first.get_attribute("href")
                    pays_on(page, part, page.get_by_text("What Mine Co sees").first.get_attribute("href"))
                    makes_a_wallet(page, part)
                    known_suppliers(page)
                    orders(page)
                    lists(page)
                    with sqlite3.connect(next(Path(data).rglob("practice-ledger.db"))) as ledger:  # a customer pays
                        ledger.execute(
                            "INSERT INTO received(units, tx, payer, memo) VALUES(20000000000, 'more', '', '')"
                        )
                    approvers(page)
                    kept = page.evaluate("[JSON.stringify(localStorage), sessionStorage.getItem('bankfile-token')]")
                else:  # the same company in another size, with the keys that the demo made
                    page.goto(SITE)
                    fill = """([kept, token]) => { for (const [k, v] of Object.entries(JSON.parse(kept)))
                        localStorage.setItem(k, v); sessionStorage.setItem('bankfile-token', token) }"""
                    page.evaluate(fill, kept)
                    page.reload()
                    page.wait_for_selector("text=Look at the normal pages")
                    look("demo")
                page.goto(f"{SITE}/{part}")  # what Ore Ltd sees, who gets a part of the bill
                page.wait_for_selector("text=100.00 USD is set aside for you")
                look("part")
                for name, places in PAGES.items():
                    page.goto(f"{SITE}/#/demo")
                    page.get_by_role("button", name=f"As {name.title()}").click()
                    page.wait_for_selector("nav")
                    for place in places:
                        page.goto(f"{SITE}/#/{place}")
                        page.wait_for_timeout(250)
                        settle(page)
                        look(f"{name}-{place}")
                page.goto(f"{SITE}/#/pay?reference=RF88%202026%200042&amount=1480.00")
                page.wait_for_selector("text=Copy the address")
                look("pay")
        finally:
            server.send_signal(signal.SIGTERM)
    print(f"{seen} pages looked at, {len(faults)} faults", *dict.fromkeys(faults), sep="\n  ")
    return bool(faults)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
