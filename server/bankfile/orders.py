"""Who ordered what. The one check for an account that this company has not paid before.

A colleague writes down an order: from whom, up to how much, and the contact that the supplier gave then. When a bill
asks for money to an unknown account, that colleague says which order it is for, and a private link goes to the contact
of the order, never to one that came with the bill. Only who has the link can say where to pay (contract: vouch and
link_payee). So a false bill, a changed account and "we lost our old account" all end at the supplier who was asked."""

import re
from difflib import SequenceMatcher

from . import rules
from .core import Part, Problem
from .store import now


def contact_of(text):
    """(kind, plain form) of an e-mail address or a telephone number, or ("", "")."""
    text = " ".join((text or "").split())
    if re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s.,;<>]+", text) and text.isascii():
        return "e-mail address", text.lower()
    digits = re.sub(r"\D", "", text)
    if 7 <= len(digits) <= 15 and re.fullmatch(r"[+0-9 ()/.-]+", text):
        return "telephone number", digits
    return "", ""


def alike(one, other):
    """Whether two names may be of one company, such as "Steel Ltd" and "Stee1 Limited"."""
    a, b = ("".join(c for c in name.lower() if c.isalnum()) for name in (one, other))
    return SequenceMatcher(None, a, b).ratio() > 0.6 or a[:4] == b[:4]


class Orders(Part):
    def __init__(self, shared, suppliers):
        super().__init__(shared)
        self.suppliers = suppliers

    def note(self, user, supplier, amount, contact, signature=""):
        """`signature`: by the key of this person's page, so that nobody can change the contact here later."""
        supplier, contact, cents = rules.one_line(supplier, 100), rules.one_line(contact, 100), rules.to_cents(amount)
        if not supplier or not cents:
            raise Problem("Say from whom you ordered, and for how much at most, such as 1250.00.")
        if not contact_of(contact)[0]:
            raise Problem("Give the e-mail address or telephone number that you ordered with.")
        order = self.store.run(
            "INSERT INTO orders(who, supplier, cents, contact, signature, at, last_file)"
            " VALUES(?,?,?,?,?,?,(SELECT COALESCE(MAX(id), 0) FROM files))",
            *(user["name"], supplier, cents, contact, signature, now()),
        ).lastrowid
        self.store.note(user["name"], f"wrote down an order from {supplier}, up to {rules.money(cents)}")
        return order

    def _order(self, order_id):
        order = self.store.one("SELECT * FROM orders WHERE id=?", order_id)
        if not order:
            raise Problem("There is no such order.")
        return order

    def unknown_accounts(self):
        """Suppliers whose lines wait because nobody has said yet who ordered from them, with their first line."""
        return self.store.all(
            "SELECT s.id, s.name, s.state, SUM(l.cents) AS cents, l.reference, l.file_id"
            " FROM lines l JOIN suppliers s ON s.id=l.supplier_id"
            " WHERE l.state='held' AND l.hold='supplier' GROUP BY s.id ORDER BY l.id"
        )

    def written_later(self, order, account):
        """An order that was written down after the bill came may be the thief's story, told by a colleague in a hurry, so it
        opens no account. An older bill of the same name counts too: the thief may send a second one from elsewhere."""
        before = self.store.all(
            "SELECT DISTINCT s.id, s.state, l.name FROM lines l JOIN suppliers s ON s.id=l.supplier_id WHERE l.file_id<=?",
            order["last_file"],
        )
        return any(b["id"] == account or b["state"] != "linked" and alike(b["name"], order["supplier"]) for b in before)

    def own(self, user, order_id, account):
        """The order, when this person wrote it and it stands for no other account."""
        order = self._order(order_id)
        if order["who"] != user["name"]:
            raise Problem("Only the colleague who ordered can say this.")
        if order["account"] and order["account"] != account:
            raise Problem("This order belongs to another account already.")
        return order

    def usable(self, user, order_id, account):
        """The order that may let this account in now."""
        order = self.own(user, order_id, account)
        if self.written_later(order, account):
            raise Problem("You wrote this order down after the bill came, so BankFile does not pay this bill.")
        return order

    def new_supplier(self, user, order_id, account):
        """A usable order from somebody whom the company does not pay yet. A supplier it pays already keeps one identity, so
        the contract knows the invoices of all accounts of that supplier."""
        order = self.usable(user, order_id, account)
        if self.known(order, account):
            raise Problem(
                "The company pays this supplier already. Say that the account is theirs, and no link is needed."
            )
        return order

    def known(self, order, account):
        """The supplier whom the company pays already at the contact of this order, under a name that is alike, or None.
        This bill then only names another bank account of the same supplier."""
        for other in self.store.all(
            "SELECT s.id, o.supplier, o.contact FROM orders o JOIN suppliers s ON s.id=o.account"
            " WHERE s.state='linked' AND s.id<>? ORDER BY s.id",
            account,
        ):
            if contact_of(other["contact"]) == contact_of(order["contact"]) and alike(
                other["supplier"], order["supplier"]
            ):
                return other["id"]
        return None

    def make_link(self, user, order_id, account):
        """The contract knows now who ordered. Returns the code that opens the supplier's private page."""
        order = self.new_supplier(user, order_id, account)
        self.store.run("UPDATE orders SET account=? WHERE id=?", account, order_id)
        return self.suppliers.invite(user, account, order)

    def of_account(self, account):
        return self.store.one("SELECT * FROM orders WHERE account=? ORDER BY id DESC LIMIT 1", account)
