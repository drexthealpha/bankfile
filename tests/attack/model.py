"""An honest in-memory server that follows the rules, and broken copies of it.

It only checks the tests: the honest one must pass, each broken one must be caught.
It says nothing about the real server.
"""

import re
import threading
import unicodedata
import xml.etree.ElementTree as ET
from decimal import Decimal

import clock
from payment_files import BOLT, STEEL, Q
from target import Entry, Reply, Target

# broken copy -> a case that must catch it
MUTANTS = {
    "key_has_file_number": "F05",
    "key_has_amount": "F13",
    "key_has_name": "F11",
    "key_not_normalised": "F07",
    "key_case_kept": "F08",
    "key_without_supplier": "F10",
    "no_reference_paid": "F02",
    "any_currency": "F18",
    "no_control_sum": "F20",
    "no_count": "F21",
    "no_inner_sum": "F22",
    "negative_made_positive": "F15",
    "loose_amounts": "F17",
    "entities_on": "F25",
    "comment_cuts_text": "F30",
    "one_person_twice": "P02",
    "anyone_approves": "P03",
    "altered_line_paid": "P04",
    "never_expires": "P06",
    "cancel_ignored": "P07",
    "one_resumes": "P08",
    "repeat_any_amount": "P09",
    "same_person_repeat": "P10",
    "unsigned_link": "P11",
    "one_swaps_address": "P12",
    "swap_at_once": "P13",
    "address_not_bound": "P14",
    "no_lock": "C01",
    "forgets_after_crash": "C03",
    "pays_nothing": "F01",
    "unclean_paid": "M01",
    "list_members_forgotten": "M03",
    "hyphen_splits": "M07",
    "contained_paid": "M04",
    "late_contact_believed": "T03",
    "link_goes_astray": "T02",
    "any_page_signs": "T05",
    "contained_by_letters": "M05",
    "contained_any_supplier": "M06",
    "same_amount_paid": "R01",
    "same_amount_any_supplier": "R04",
    "expected_ignored": "R05",
    "expected_beats_key": "R06",
    "passed_on_twice": "B01",
    "parts_over_the_bill": "B06",
    "anyone_passes_on": "B02",
    "anyone_hands_on": "B07",
    "part_used_twice": "B07",
    "one_allows": "B08",
    "offer_outlives": "B03",
    "offer_for_any_approval": "B09",
    "early_without_offer": "B04",
    "cancelled_bill_used": "B10",
    "old_offer_comes_back": "B11",
    "one_limit_for_all": "B12",
    "early_not_remembered": "B05",
    "statement_repeats": "S01",
    "opening_fixed": "S01",
    "statement_again": "S03",
}
NETS = [m for m, code in MUTANTS.items() if code[0] in "MRS"]  # faults in the later rules


DATE = r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{2,4}|[0-9]{4}-[0-9]{2}-[0-9]{2}"


def numbers(text):
    """The invoice-like words of a text: words with a digit, without dates, letters and digits only."""
    words = re.split(r"[\s,;+&]+|[/-](?=[A-Za-z]+-?[0-9])", text.upper())
    return ["".join(c for c in w if c.isalnum()) for w in words if re.search("[0-9]", w) and not re.fullmatch(DATE, w)]


def named(text, split_hyphens=False):
    """(invoices named, is the text one number or a clean list)"""
    parts = re.split(r"-" if split_hyphens else r"\s*[,;+&\n]\s*|\s+-\s+|\s+(?:und|and)\s+", text.strip())
    clean = [
        p
        for p in parts
        if re.fullmatch(r"[^\s+]*[0-9][^\s]*", p) and not re.fullmatch(DATE, p) and len(numbers(p)) == 1
    ]
    found = [numbers(p)[0] for p in clean]
    if len(parts) > 1:
        return numbers(text), len(clean) == len(parts) and len(set(found)) == len(found)
    return numbers(text), len(numbers(text)) <= 1


D0 = Decimal(10000)


class Model(Target):
    limit, wait = "100", 1

    def __init__(self, bug=None):
        self.bug, self.chain, self.paid, self.lock = bug, [], {}, threading.RLock()
        self.batches, self.repeats, self.resumers, self.paused = {}, {}, set(), False
        self.address = {STEEL: "addr-steel", BOLT: "addr-bolt"}
        self.owner = {v: k for k, v in self.address.items()}
        self.nets = bug is None or bug in NETS  # other faults are tested without the later rules in front of them
        self.texts, self.expected, self.told, self.closing = [], False, 0, D0
        self.links, self.bills, self.allowed, self.asked = {}, {}, {STEEL: Decimal(9000)}, {}
        self.pending, self.first, self.down, self.n = {}, {}, False, 0

    def start(self):
        self.__init__(self.bug)

    def stop(self):
        pass

    def ledger(self):
        return list(self.chain)

    def key(self, line, number):
        iban, amount, ref, name = line
        if self.bug != "key_not_normalised":
            ref = "".join(c for c in ref if c.isalnum())
        ref = ref if self.bug == "key_case_kept" else ref.upper()
        extra = {"key_has_file_number": number, "key_has_amount": amount, "key_has_name": name}.get(self.bug)
        return ("" if self.bug == "key_without_supplier" else iban, ref, extra)

    def read(self, xml):
        text = xml
        if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
            if self.bug != "entities_on":
                raise ValueError("document type not allowed")
            path = re.search(rb'SYSTEM "file://([^"]+)"', xml)
            return [], open(path[1]).read() if path else ""
        if self.bug == "comment_cuts_text":
            text = re.sub(rb"<!--.*?-->[^<]*", b"", xml)
        root = ET.fromstring(text)
        if root.tag != Q + "Document":
            raise ValueError("not a payment file")
        head, blocks = root[0].find(Q + "GrpHdr"), root[0].findall(Q + "PmtInf")
        lines, everything = [], []
        for block in blocks:
            amounts = []
            for tx in block.iter(Q + "CdtTrfTxInf"):
                amt = tx.find(f"{Q}Amt/{Q}InstdAmt")
                plain = re.fullmatch(r"[0-9]+(\.[0-9]{1,2})?", amt.text)
                value = Decimal(amt.text.replace(",", ""))
                amounts.append(value)
                if self.bug == "negative_made_positive":
                    value = abs(value)
                elif not plain and self.bug != "loose_amounts":
                    continue
                if not value.is_finite() or value <= 0 or (amt.get("Ccy") != "EUR" and self.bug != "any_currency"):
                    continue
                iban = re.sub(r"\s", "", tx.find(f"{Q}CdtrAcct/{Q}Id/{Q}IBAN").text).upper()
                ref = " ".join(x.text or "" for x in tx.iter(Q + "Ustrd"))
                ref = unicodedata.normalize("NFC", ref)
                if not any(c.isalnum() for c in ref):
                    if self.bug != "no_reference_paid":
                        continue
                    ref = tx.findtext(f".//{Q}EndToEndId")
                lines.append((iban, value, ref, tx.findtext(f"{Q}Cdtr/{Q}Nm")))
            everything += amounts
            if self.bug not in ("no_inner_sum", "no_control_sum") and Decimal(block.findtext(Q + "CtrlSum")) != sum(
                amounts
            ):
                raise ValueError("block sum")
        if self.bug != "no_control_sum" and Decimal(head.findtext(Q + "CtrlSum")) != sum(everything):
            raise ValueError("control sum")
        if self.bug != "no_count" and int(head.findtext(Q + "NbOfTxs")) != len(everything):
            raise ValueError("count")
        return lines, head.findtext(Q + "MsgId")

    def upload(self, xml):
        try:
            lines, number = self.read(xml)
        except (ValueError, ArithmeticError, ET.ParseError, LookupError) as e:
            return Reply(False, str(e), None)
        self.n += 1
        self.batches[self.n] = dict(lines=lines, number=number, who=[], end=0, off=False, address=dict(self.address))
        return Reply(True, f"{number} {lines[:3]}", self.n)

    def approve(self, b, who, seconds=60):
        if b and (who in "AB" or self.bug == "anyone_approves"):
            batch = self.batches[b]
            over = batch["off"] or (clock.now() >= batch["end"] and self.bug != "never_expires")
            if over or not batch["who"]:  # approvals start from zero
                batch.update(who=[], off=False, end=clock.now() + seconds, address=dict(self.address))
            batch["who"].append(who)
        return Reply(True, "")

    def approved(self, b):
        need = 2 if sum(x[1] for x in b["lines"]) > Decimal(self.limit) else 1
        people = b["who"] if self.bug == "one_person_twice" else set(b["who"])
        return (
            len(people) >= need
            and not self.paused
            and not b["off"]
            and (clock.now() < b["end"] or self.bug == "never_expires")
        )

    def pay(self, b, changed=None):
        if not b or self.down or self.bug == "pays_nothing":
            return Reply(False, "no")
        b = self.batches[b]
        if self.bug == "no_lock":
            return self._pay(b, changed)
        with self.lock:
            return self._pay(b, changed)

    def _pay(self, b, changed):
        if not self.approved(b) or (changed and self.bug != "altered_line_paid"):
            return Reply(False, "not approved")
        for line in changed or b["lines"]:
            iban, amount = line[:2]
            to = self.address.get(iban)
            if not to or (b["address"].get(iban) != to and self.bug != "address_not_bound"):
                continue
            k = self.key(line, b["number"])
            found, clean = named(line[2], self.bug == "hyphen_splits")
            if self.nets and not clean and self.bug != "unclean_paid":
                continue
            if (
                not self.expected
                and self.nets
                and self.bug != "same_amount_paid"
                and k not in self.repeats
                and any(p[3] == amount and (p[0] == iban or self.bug == "same_amount_any_supplier") for p in self.texts)
            ):
                continue
            if (
                self.nets
                and k not in self.paid
                and self.bug != "contained_paid"
                and any(self.inside(iban, line[2], found, p) for p in self.texts)
            ):
                continue
            if k in self.paid and not (self.expected and self.bug == "expected_beats_key"):
                ok = self.repeats.get(k)
                if not ok or (ok[0] != amount and self.bug != "repeat_any_amount"):
                    continue
                if ok[1] == self.paid[k] and self.bug != "same_person_repeat":
                    continue
                del self.repeats[k]
            if self.bug == "no_lock":
                clock.sleep(0.05)
            self.texts.append((iban, found[:1] if self.bug == "list_members_forgotten" else found, line[2], amount))
            self.paid[k] = b["who"][0]
            self.n += 1
            self.chain.append(Entry(self.n, to, self.owner.get(to, iban), amount))
        return Reply(True, "")

    def inside(self, iban, text, found, paid):
        """Does this text contain the number of an earlier payment to the same supplier, as a whole number?"""
        if paid[0] != iban and self.bug != "contained_any_supplier" or not paid[1]:
            return False

        def digits(x):
            return re.sub("^[A-Z]+", "", x)

        if self.bug == "contained_by_letters":
            return any(digits(p) in f for f in found for p in paid[1])
        return any(digits(p) == digits(f) for f in found for p in paid[1])

    def pay_altered(self, b, amount=None, iban=None):
        self.approve(b, "B")
        i, a, r, n = self.batches[b]["lines"][0]
        return self.pay(b, [(iban or i, Decimal(amount or a), r, n)])

    def submit(self, xml):
        up = self.upload(xml)
        if up.batch:
            self.approve(up.batch, "A"), self.approve(up.batch, "B"), self.pay(up.batch)
        return up

    def submit_expected(self, xml):
        self.expected = self.bug != "expected_ignored"
        self.submit(xml)
        self.expected = False

    def bill(self, xml):
        self.n += 1
        self.bills[self.n] = {"line": self.read(xml)[0][0], "used": Decimal(0), "offer": None, "parts": {}}
        return self.n

    def cancel_bill(self, bill):
        self.bills[bill]["off"] = self.bug != "cancelled_bill_used"

    def _signs(self, bill, by):
        if self.bills[bill].get("off"):
            return False
        return by == "supplier" or self.bug == "anyone_passes_on"

    def pass_on(self, bill, iban, amount=None, by="supplier"):
        b = self.bills[bill]
        whole = b["line"][1]
        amount = whole if amount is None else Decimal(amount)
        left = whole - b["used"]
        ok = self._signs(bill, by) and (amount <= left or self.bug == "passed_on_twice" and amount == whole)
        ok = ok or self._signs(bill, by) and self.bug == "parts_over_the_bill" and amount < whole
        ok = ok and (b["used"] + amount <= self.may_use(b["line"][0]) or self.bug == "parts_over_the_bill")
        if ok:
            b["used"] += amount
            b["parts"][iban] = b["parts"].get(iban, 0) + amount
        return Reply(ok, "")

    def hand_on(self, bill, iban, other, amount, by="owner"):
        parts, amount = self.bills[bill]["parts"], Decimal(amount)
        ok = (by == "owner" or self.bug == "anyone_hands_on") and 0 < amount <= parts.get(iban, 0)
        if ok:
            parts[iban] -= 0 if self.bug == "part_used_twice" else amount
            parts[other] = parts.get(other, 0) + amount
        return Reply(ok, "")

    def may_use(self, iban):
        return sum(self.allowed.values()) if self.bug == "one_limit_for_all" else self.allowed.get(iban, 0)

    def allow(self, amount, who, iban=STEEL):
        amount, asked = Decimal(amount), self.asked.get(iban)
        if amount <= self.allowed.get(iban, 0) or self.bug == "one_allows" or asked not in (None, (amount, who)):
            self.allowed[iban] = amount
            self.asked.pop(iban, None)
        else:
            self.asked[iban] = (amount, who)
        return Reply(True, "")

    def offer(self, bill, amount, by="supplier"):
        ok = self._signs(bill, by) and 0 < Decimal(amount) <= self.bills[bill]["line"][1]
        ok = ok and not self.bills[bill]["used"]
        if ok:
            self.bills[bill]["offer"] = Decimal(amount)
        return Reply(ok, "")

    def approve_same(self, bill):
        if self.bug != "old_offer_comes_back":
            self.bills[bill]["offer"] = None

    def approve_again(self, bill, xml):
        self.old_offer = self.bills[bill]["offer"]
        return self.bill(xml)

    def pay_early(self, bill, who, claimed=None):
        b = self.bills[bill]
        if claimed and self.bug == "offer_for_any_approval" and Decimal(claimed) == self.old_offer:
            b["offer"] = self.old_offer
        iban, amount, ref, _ = b["line"]
        key = self.key(b["line"], None)
        less = b["offer"] or (self.bug == "early_without_offer" and amount)
        if not less or key in self.paid or (b["used"] and self.bug != "offer_outlives"):
            return Reply(False, "")
        if self.bug != "early_not_remembered":
            self.paid[key] = who
            self.texts.append((iban, named(ref)[0], ref, less))
        b["offer"], self.n = None, self.n + 1
        self.chain.append(Entry(self.n, self.address[iban], iban, less))
        return Reply(True, "")

    def statement(self):
        new = self.chain[0 if self.bug == "statement_repeats" else self.told :]
        if not new and self.bug != "statement_again":
            return None
        new = new or self.chain
        opening = D0 if self.bug == "opening_fixed" else self.closing
        self.told, self.closing = len(self.chain), opening - sum(e.amount for e in new)

        def amount(x, side):
            return f"<Amt>{x}</Amt><CdtDbtInd>{side}</CdtDbtInd>"

        balances = "".join(
            f"<Bal><Tp><CdOrPrtry><Cd>{c}</Cd></CdOrPrtry></Tp>{amount(x, 'CRDT')}</Bal>"
            for c, x in (("OPBD", opening), ("CLBD", self.closing))
        )
        entries = "".join(f"<Ntry>{amount(e.amount, 'DBIT')}</Ntry>" for e in new)
        return f'<Document xmlns="camt">{balances}{entries}</Document>'

    def approve_repeat(self, iban, ref, amount, who):
        self.repeats[self.key((iban, Decimal(amount), ref, None), None)] = (Decimal(amount), who)

    def cancel(self, b, who):
        self.batches[b]["off"] = self.bug != "cancel_ignored"

    def pause(self, who):
        self.paused, self.resumers = True, set()

    def resume(self, who):
        self.resumers.add(who)
        self.paused = len(self.resumers) < (1 if self.bug == "one_resumes" else 2)

    def new_supplier(self):
        self.n += 1
        return f"DE{self.n:020d}"

    def link(self, iban, signed=True, who="A"):
        if signed or self.bug == "unsigned_link":
            self.address[iban] = f"addr-{iban}"
            self.owner[self.address[iban]] = iban

    def request_change(self, iban, by):
        new = f"new-{iban}"
        if by in ("old", "AB") or self.bug == "one_swaps_address":
            self.pending[iban] = (new, clock.now() + (0 if self.bug == "swap_at_once" else self.wait))
        return new

    def ordered(self, iban, contact, first=True, who="D"):
        if first or self.bug == "late_contact_believed":
            self.links[iban] = contact
            return Reply(True, "", 1)
        return Reply(False, "", 1)

    def opened(self, iban):
        self.address[iban] = address = f"at-{iban}"
        self.owner[address] = "thief" if self.bug == "link_goes_astray" else self.links[iban]
        return address

    def approve_elsewhere(self, b, who):
        if self.bug == "any_page_signs":
            self.approve(b, who)
        return Reply(self.bug == "any_page_signs", "")

    def apply_change(self, iban):
        new, when = self.pending.get(iban, (None, 0))
        if new and clock.now() >= when:
            self.address[iban] = new

    def submit_and_kill(self, xml, seconds):
        self.submit(xml)

    def wipe(self):
        self.batches = {}
        if self.bug == "forgets_after_crash":
            self.paid = {}

    def restart(self):
        self.wipe()

    def cut_network(self):
        self.down = True

    def restore_network(self):
        self.down = False
