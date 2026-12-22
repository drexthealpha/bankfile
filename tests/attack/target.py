"""What a server under attack must be able to do. Anything not offered is MISSING."""
from collections import namedtuple

Entry = namedtuple("Entry", "id address iban amount")   # one payment, read from the ledger
Reply = namedtuple("Reply", "ok text batch", defaults=(None,))


class Missing(Exception):
    """The target has no such step."""


def _missing(name):
    def step(self, *args, **kwargs):
        raise Missing(name)
    return step


class Target:
    """People: A and B are approvers, X is not. Times are in seconds."""
    name = "?"
    limit = None        # a batch above this total needs two approvers
    clean_each = False  # True: a new company for every case, so that equal amounts in two cases do not meet
    wait = None         # delay before a new supplier address counts


for _name in (
    "start stop restart wipe "              # wipe: lose the server's own records, keep the chain
    "ledger "                               # -> [Entry], from the chain, never from the server
    "submit "                               # (xml) whole normal route, all approvals -> Reply
    "upload "                               # (xml) prepare only -> Reply with batch
    "approve "                              # (batch, who, seconds=None) -> Reply
    "pay "                                  # (batch) -> Reply
    "pay_altered "                          # (batch, amount=None, iban=None): B approves, then a changed line is sent
    "approve_repeat "                       # (iban, ref, amount, who) -> Reply; pays when batch is sent again
    "cancel pause resume "                  # (batch, who) / (who) / (who)
    "new_supplier "                         # () -> iban with no address linked
    "link "                                 # (iban, signed=True, who="A") -> Reply
    "request_change "                       # (iban, by) by is "old", "A" or "AB" -> new address
    "apply_change "                         # (iban) -> Reply
    "submit_and_kill "                      # (xml, seconds): kill -9 that long after sending
    "submit_expected "                      # (xml) like submit; a person marks the held line as an expected equal payment
    "statement "                            # () -> camt.053 bytes, or None when nothing is new
    "cut_network restore_network"           # server cannot reach the ledger
).split():
    setattr(Target, _name, _missing(_name))
