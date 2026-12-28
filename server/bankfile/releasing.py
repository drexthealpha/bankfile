"""What people do with held lines: name the invoice, split, release with a reason, reject."""

import json

from . import rules
from .core import Part, Problem, ask_ledger
from .judging import SAME_NUMBER


class Releasing(Part):
    def __init__(self, shared, suppliers, judging):
        super().__init__(shared)
        self.suppliers, self.judging = suppliers, judging

    def held(self, line_id, *kinds):
        line = self.store.one("SELECT * FROM lines WHERE id=?", line_id)
        if not line or line["state"] != "held" or (kinds and line["hold"] not in kinds):
            raise Problem("This line has changed. Look at the page again.")
        return line

    def set_references(self, who, line_id, parts):
        """The clerk says which invoices a line pays: [(invoice number, amount text)]. One part names the whole line;
        with more parts the line is split, and the amounts must add up to the original exactly."""
        line = self.held(line_id, "reference", "many", "unclear")
        parts = [(" ".join(r.split()), a.strip()) for r, a in parts if r.strip() or a.strip()]
        names = [rules.same_number(r) for r, _ in parts]
        if not parts or not all(names) or any(len(r) > 140 or set(r) & set(",;+&|") for r, _ in parts):
            raise Problem("Type exactly one invoice number for each part.")
        if len(set(names)) < len(names):
            raise Problem("Each invoice may be named only once.")
        amounts = [line["cents"]] if len(parts) == 1 and not parts[0][1] else [rules.to_cents(a) for _, a in parts]
        if not all(amounts) or sum(amounts) != line["cents"]:
            raise Problem(f"The parts must have plain amounts that add up to exactly {rules.money(line['cents'])}.")
        columns = (
            "file_id, payment_info_id, instruction_id, end_to_end_id, name, account, account_is_iban, currency,"
            " original_text, remittance, date, supplier_id"
        )
        with self.store.change() as db:
            for position, ((reference, _), cents) in enumerate(zip(parts, amounts)):
                if position:
                    new = db.execute(
                        "SELECT MAX(part)+1 FROM lines WHERE file_id=? AND number=?", (line["file_id"], line["number"])
                    ).fetchone()[0]
                    db.execute(
                        f"INSERT INTO lines({columns}, number, part, reference, shape, cents, amount_text, state)"
                        f" SELECT {columns}, number, ?, ?, 'one', ?, ?, 'held' FROM lines WHERE id=?",
                        (new, reference, cents, rules.money(cents), line_id),
                    )
                else:
                    db.execute(
                        "UPDATE lines SET reference=?, shape='one', cents=?, amount_text=?, part=MAX(part,?) WHERE id=?",
                        (reference, cents, rules.money(cents), int(len(parts) > 1), line_id),
                    )
            what = ", ".join(f"{r} {rules.money(c)}" for (r, _), c in zip(parts, amounts))
            self.store.note(who, f"named the invoices on file {line['file_id']}, line {line['number']}: {what}")
        self.judging.check_lines(line["file_id"])

    def clear_doubt(self, user, line_id, reason, expected=False):
        """An approver says why a line that looks like an earlier payment is another one. With `expected`, equal amounts
        to this supplier (rent, for example) no longer raise the doubt. When the number itself looks like a paid one, two
        approvers must say so."""
        line, reason = self.held(line_id, "doubt"), " ".join(reason.split())[:200]
        if user["role"] != "approver":
            raise Problem("Only an approver can release this line.")
        if not reason:
            raise Problem("Write the reason.")
        supplier = self.suppliers.get(line["supplier_id"])
        keys = {self.judging.key(supplier, r): r for r in self.judging.hidden_in(line)}
        paid = ask_ledger(self.ledger.paid_many, set(keys))
        doubts = self.judging.doubts(
            line, supplier, [r for k, r in keys.items() if paid[k].count and k.hex() not in json.loads(line["keys"])]
        )
        first = {k: self.judging.first_yes(line, k) for k in doubts if k.startswith(SAME_NUMBER)}
        if user["name"] in first.values():
            raise Problem("You gave your reason already. A second approver must give one too.")
        cleared = [k if first.get(k, True) else f"yes:{user['name']}:{k}" for k in doubts]
        with self.store.change() as db:
            db.execute(
                "UPDATE lines SET cleared=? WHERE id=?",
                (json.dumps(json.loads(line["cleared"]) + cleared), line_id),
            )
            if expected:
                db.execute(
                    "INSERT OR REPLACE INTO expected VALUES(?,?,?,?)",
                    (supplier["id"], line["cents"], user["name"], reason),
                )
            self.store.note(
                user["name"],
                f"released file {line['file_id']}, line {line['number']} ({line['reference']}): {reason}"
                + (f". Equal payments of {rules.money(line['cents'])} are expected" if expected else ""),
            )
        self.judging.check_lines(line["file_id"])

    def stop_expecting(self, user, supplier_id, cents):
        if user["role"] != "approver":
            raise Problem("Only an approver can change this.")
        self.store.run("DELETE FROM expected WHERE supplier_id=? AND cents=?", supplier_id, cents)
        self.store.note(
            user["name"],
            f"no longer expects equal payments of {rules.money(cents)} to {self.suppliers.get(supplier_id)['name']}",
        )

    def try_again(self, who, line_id):
        line = self.held(line_id, "ledger")
        self.store.run("UPDATE lines SET hold=NULL, reason='' WHERE id=?", line_id)
        self.judging.check_lines(line["file_id"])

    def reject(self, who, line_id):
        with self.store.change():
            line = self.store.one("SELECT * FROM lines WHERE id=?", line_id)
            if not line or line["state"] not in ("held", "ready"):
                raise Problem("This line can no longer be rejected.")
            self.store.run(
                "UPDATE lines SET state='refused', code='NARR', hold=NULL, reason=? WHERE id=?",
                f"Rejected by {who}. {line['reason']}".strip(),
                line_id,
            )
            self.store.note(who, f"rejected file {line['file_id']}, line {line['number']}")
        self.judging.check_lines()
