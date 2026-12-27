"""Who ordered what. The one check for an account that this company has not paid before.

A colleague writes down an order: from whom, up to how much, and the contact that the supplier gave then. When a bill
asks for money to an unknown account, that colleague says which order it is for, and a private link goes to the contact
of the order, never to one that came with the bill. Only who has the link can say where to pay (contract: vouch and
link_payee). So a false bill, a changed account and "we lost our old account" all end at the supplier who was asked."""

import json
import re
from difflib import SequenceMatcher

from . import rules
from .core import Problem
from .store import now

# Anybody can have an address there, so the part after the @ does not say whose it is.
FREE_MAIL = set(
    "gmail.com googlemail.com outlook.com hotmail.com live.com msn.com yahoo.com ymail.com icloud.com me.com mac.com"
    " aol.com gmx.com gmx.de gmx.net web.de t-online.de proton.me protonmail.com mail.com mail.ru yandex.com yandex.ru"
    " orange.fr free.fr laposte.net wanadoo.fr libero.it zoho.com qq.com 163.com fastmail.com tutanota.com".split()
)


def contact_of(text):
    """(kind, plain form) of an e-mail address or a telephone number, or ("", "")."""
    text = " ".join((text or "").split())
    if re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s.,;<>]+", text) and text.isascii():
        return "e-mail address", text.lower()
    digits = re.sub(r"\D", "", text)
    if 7 <= len(digits) <= 15 and re.fullmatch(r"[+0-9 ()/.-]+", text):
        return "telephone number", digits
    return "", ""


def same_contact(one, other):
    """Two addresses at one company are the same contact, two telephone numbers when all but the country code fits."""
    (kind, a), (other_kind, b) = contact_of(one), contact_of(other)
    if not kind or kind != other_kind:
        return False
    if kind == "telephone number":
        return a[-9:] == b[-9:] if min(len(a), len(b)) >= 9 else a == b
    host = a.rsplit("@", 1)[1]
    return a == b or (host == b.rsplit("@", 1)[1] and host not in FREE_MAIL)


def alike(one, other):
    """Whether two names may be of one company, such as "Steel Ltd" and "Stee1 Limited"."""
    a, b = ("".join(c for c in name.lower() if c.isalnum()) for name in (one, other))
    return SequenceMatcher(None, a, b).ratio() > 0.6 or a[:4] == b[:4]


class Orders:
    def note_order(self, user, supplier, amount, contact, signature=""):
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
        """An order that was written down after the bill came may be the thief's story, told by a colleague in a hurry. An
        older bill of the same name counts too: the thief may send a second one from another account."""
        before = self.store.all(
            "SELECT DISTINCT s.id, s.state, l.name FROM lines l JOIN suppliers s ON s.id=l.supplier_id WHERE l.file_id<=?",
            order["last_file"],
        )
        return any(b["id"] == account or b["state"] != "linked" and alike(b["name"], order["supplier"]) for b in before)

    def second_contact(self, user, order_id, contact):
        """Another colleague gives the contact too, without seeing the first one's. A thief's address does not come up
        twice when the second colleague looks it up for himself. Each colleague has one try."""
        order = self._order(order_id)
        kind = contact_of(order["contact"])[0]
        asked = json.loads(order["asked"])
        if user["name"] == order["who"]:
            raise Problem("Another colleague must do this.")
        if order["second"]:
            raise Problem("This is done already.")
        if user["name"] in asked:
            raise Problem("You gave a contact already. Another colleague must do this now.")
        if contact_of(contact)[0] != kind:
            raise Problem(f"Give an {kind}." if kind[0] == "e" else f"Give a {kind}.")
        same = same_contact(order["contact"], contact)
        self.store.run(
            "UPDATE orders SET asked=?, second=? WHERE id=?",
            *(json.dumps([*asked, user["name"]]), user["name"] if same else "", order_id),
        )
        what = "gave the same contact" if same else "gave ANOTHER contact"
        self.store.note(user["name"], f"{what} for the order from {order['supplier']} of {order['who']}")
        if not same:
            raise Problem(
                f"{order['who']} gave another contact for {order['supplier']}. The bill may be false. Nothing is paid. Look "
                "at the order together: who is right?"
            )

    def _order_for(self, user, order_id, account):
        """The order that this person may use for this account now."""
        order = self._order(order_id)
        if order["who"] != user["name"]:
            raise Problem("Only the colleague who ordered can say this.")
        if order["account"] and order["account"] != account:
            raise Problem("This order belongs to another account already.")
        if self.written_later(order, account) and not order["second"]:
            raise Problem(
                "You wrote this order down after the bill came. Another colleague must first give the contact too, on the "
                "page Orders."
            )
        return order

    def make_link(self, user, order_id, account):
        """The contract knows now who ordered. Returns the code that opens the supplier's private page."""
        order = self._order_for(user, order_id, account)
        self.store.run("UPDATE orders SET account=? WHERE id=?", account, order_id)
        return self.invite(user, account, order)

    def order_of(self, account):
        return self.store.one("SELECT * FROM orders WHERE account=? ORDER BY id DESC LIMIT 1", account)
