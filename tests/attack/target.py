"""What a server under attack must be able to do. Anything not offered is MISSING.

People: A and B are approvers, X is not. A ordered from the suppliers, unless a case says otherwise. Times are in seconds."""

from collections import namedtuple

Entry = namedtuple("Entry", "id address iban amount")  # one payment, read from the ledger
Reply = namedtuple("Reply", "ok text batch", defaults=(None,))


class Missing(Exception):
    """The target has no such step."""


def _missing(name):
    def step(self, *args, **kwargs):
        raise Missing(name)

    return step


class Target:
    limit = None  # a batch above this total needs two approvers
    wait = None  # delay before a new supplier address counts


for _name in (
    (
        "start stop restart wipe "  # start: a new company; wipe: lose the server's own records, keep the ledger
        "ledger "  # -> [Entry], from the ledger, never from the server
        "submit "  # (xml) whole normal route, all approvals -> Reply
        "upload "  # (xml) prepare only -> Reply with batch
        "approve "  # (batch, who, seconds=None) -> Reply; seconds: how long the approval holds
        "pay "  # (batch) -> Reply
        "pay_altered "  # (batch, amount=None, iban=None): B approves, then a changed line is sent
        "approve_repeat "  # (iban, ref, amount, who) -> Reply; pays when the batch is sent again
        "cancel pause resume "  # (batch, who) / (who) / (who)
        "new_supplier "  # () -> iban with no address linked
        "link "  # (iban, signed=True, who="A") -> Reply; signed: with the code of the link that `who` sent
        "request_change "  # (iban, by) by is "old" or "A" -> new address
        "ordered "  # (iban, contact, first=True, who="D") a colleague says which order the bill is for -> Reply with the order
        "opened "  # (iban) who reads the contact says where to pay -> address; its owner is the contact
        "approve_elsewhere "  # (batch, who) the approver signs on the page of a thief -> Reply
        "apply_change "  # (iban) -> Reply
        "submit_and_kill "  # (xml, seconds): kill -9 that long after sending
        "submit_expected "  # (xml) like submit; a person marks the held line as an expected equal payment
        "bill "  # (xml) an approved bill of STEEL that waits for its day -> its number
        "pass_on offer "  # (bill, iban, amount=all that is left / amount, by="supplier") the supplier, or a thief who read the link, signs -> Reply
        "hand_on "  # (bill, iban, other, amount, by="owner") who got a part pays the other with it; "thief": without its key -> Reply
        "allow "  # (amount, who, iban=STEEL) an approver says how much may be set aside for the bills of this supplier -> Reply
        "pay_early "  # (bill, who, claimed=None) an approver pays what was offered, or what a changed server claims -> Reply
        "cancel_bill "  # (bill) B cancels it
        "approve_same "  # (bill) B cancels the bill, and A and B approve the same list again
        "approve_again "  # (bill, xml) B cancels the bill, and B alone approves the same invoice as this file has it -> its number
        "statement "  # () -> camt.053 bytes, or None when nothing is new
        "cut_network restore_network"  # the server cannot reach the ledger
    ).split()
):
    setattr(Target, _name, _missing(_name))
