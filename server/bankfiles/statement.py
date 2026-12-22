"""Writes the two answers to the accounting system: the camt.053 bank statement and the pain.002 status report.

Both are checked against the official ISO 20022 schema before they leave this module."""

import hashlib
import json

from lxml import etree

from . import xmlsafe
from .values import creditor_reference, money, one_line, to_cents

CAMT, PAIN2 = "camt.053.001.02", "pain.002.001.03"
STATUS = {"paid": "ACSC", "refused": "RJCT", "ready": "PDNG", "held": "PDNG", "batched": "PDNG", "sending": "PDNG"}


class NotBalanced(ValueError):
    """The movements do not explain the change in balance, so no statement may be produced."""


def payment(file, line, tx: str, at: str) -> dict:
    """The movement for one line of a file that was paid. `tx` is your payment's id, `at` its time as ISO 8601 text."""
    cents = to_cents(line.amount_text)
    if not cents:
        raise ValueError(f"line {line.row} has no amount in whole cents: {line.amount_text!r}")
    return {
        "kind": "payment",
        "cents": cents,
        "tx": tx,
        "at": at,
        "event": f"{tx}/{line.row}",
        "msg_id": file.msg_id,
        "payment_info_id": line.payment_info_id,
        "instruction_id": line.instruction_id,
        "end_to_end_id": line.end_to_end_id,
        "name": line.name,
        "account": line.supplier_id,
        "account_is_iban": line.supplier_is_iban,
        "remittance": json.dumps(line.remittance),
        "original_text": line.reference,
        "reference": line.reference,
        "salary": line.salary,
        "batch_id": tx,
        "file_id": file.msg_id,
    }


def deposit(cents: int, tx: str, at: str, payer: str = "", memo: str = "") -> dict:
    """The movement for money that came in. `memo` is what the payer wrote."""
    return {
        "kind": "deposit",
        "cents": cents,
        "tx": tx,
        "at": at,
        "event": tx,
        "payer": payer,
        "memo": one_line(memo),
        "salary": False,
    }


def _add(parent, path, text=None, **attributes):
    """Add nested elements such as "Id/IBAN"; an empty text adds nothing, because ISO forbids empty elements."""
    if text is not None and not str(text).strip():
        return None
    namespace = etree.QName(parent).namespace
    for tag in path.split("/"):
        parent = etree.SubElement(parent, f"{{{namespace}}}{tag}")
    if text is not None:
        parent.text = str(text)
    for name, value in attributes.items():
        parent.set(name, value)
    return parent


def _short_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _finish(root, message):
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    errors = xmlsafe.schema_errors(xmlsafe.read(data), message)
    if errors:
        raise ValueError(f"{message} does not fit the ISO schema: {errors[0]}")
    return data


def _document(message, body):
    namespace = f"urn:iso:std:iso:20022:tech:xsd:{message}"
    root = etree.Element(f"{{{namespace}}}Document", nsmap={None: namespace})
    return root, _add(root, body)


def _account(parent, tag, account, is_iban):
    if account:
        _add(parent, f"{tag}/Id/IBAN" if is_iban else f"{tag}/Id/Othr/Id", account)


def _balance(statement, code, cents, currency, day):
    balance = _add(statement, "Bal")
    _add(balance, "Tp/CdOrPrtry/Cd", code)
    _add(balance, "Amt", money(abs(cents)), Ccy=currency)
    _add(balance, "CdtDbtInd", "CRDT" if cents >= 0 else "DBIT")
    _add(balance, "Dt/Dt", day)


def _remittance(detail, texts):
    """The invoice text exactly as it came, because the accounting system looks for its own words."""
    texts = [(kind, text) for kind, text in texts if text.strip()]
    if not texts:
        return
    info = _add(detail, "RmtInf")
    for kind, text in texts:
        _add(info, {"Ustrd": "Ustrd", "Nb": "Strd/RfrdDocInf/Nb", "Ref": "Strd/CdtrRefInf/Ref"}[kind], text)


def _booking(statement, event, cents, currency, direction, day, tx):
    entry = _add(statement, "Ntry")
    _add(entry, "NtryRef", _short_hash(event))
    _add(entry, "Amt", money(cents), Ccy=currency)
    _add(entry, "CdtDbtInd", direction)
    _add(entry, "Sts", "BOOK")
    _add(entry, "BookgDt/Dt", day)
    _add(entry, "ValDt/Dt", day)
    _add(entry, "AcctSvcrRef", tx[:35])
    _add(entry, "BkTxCd/Prtry/Cd", "STELLAR")
    return entry


def _salaries(statement, moves, currency, network):
    """One booking with total and count, as banks do for salaries. Whoever reads the books does not see who earns what."""
    total, transactions = sum(m["cents"] for m in moves), list(dict.fromkeys(m["tx"] for m in moves))
    entry = _booking(
        statement,
        " ".join(m["event"] for m in moves),
        total,
        currency,
        "DBIT",
        max(m["at"] for m in moves)[:10],
        transactions[0],
    )
    batch = _add(entry, "NtryDtls/Btch")
    _add(batch, "MsgId", moves[0]["msg_id"][:35])
    blocks = {m["payment_info_id"] or "" for m in moves}
    _add(batch, "PmtInfId", blocks.pop()[:35] if len(blocks) == 1 else "")
    _add(batch, "NbOfTxs", len(moves))
    _add(batch, "TtlAmt", money(total), Ccy=currency)
    _add(batch, "CdtDbtInd", "DBIT")
    more = f" and {len(transactions) - 1} more" if len(transactions) > 1 else ""
    _add(entry, "AddtlNtryInf", f"Salaries, {len(moves)} payments on {network}, transaction {transactions[0]}{more}")


def _entry(statement, move, currency, network):
    amount = money(move["cents"])
    paid = move["kind"] == "payment"
    entry = _booking(
        statement, move["event"], move["cents"], currency, "DBIT" if paid else "CRDT", move["at"][:10], move["tx"]
    )
    if paid:
        detail = _add(entry, "NtryDtls/TxDtls")
        refs = _add(detail, "Refs")
        _add(refs, "MsgId", move["msg_id"][:35])
        _add(refs, "PmtInfId", (move["payment_info_id"] or "")[:35])
        _add(refs, "InstrId", (move["instruction_id"] or "")[:35])
        _add(refs, "EndToEndId", (move["end_to_end_id"] or "NOTPROVIDED")[:35])
        _add(detail, "AmtDtls/TxAmt/Amt", amount, Ccy=currency)
        parties = _add(detail, "RltdPties")
        _add(parties, "Cdtr/Nm", (move["name"] or "")[:140])
        _account(parties, "CdtrAcct", move["account"], move["account_is_iban"])
        _remittance(
            detail, json.loads(move["remittance"]) or [("Ustrd", (move["original_text"] or move["reference"])[:140])]
        )
    elif move["payer"] or move["memo"]:
        _received(_add(entry, "NtryDtls/TxDtls"), move, amount, currency)
    words = "Paid" if paid else f"Money in from {move['payer']}" if move["payer"] else "Money in"
    _add(entry, "AddtlNtryInf", f"{words} on {network}, transaction {move['tx']}")


def _received(detail, move, amount, currency):
    """Who paid and what for. A sound creditor reference goes into the field meant for it and into the free text, because
    some accounting systems read only one of the two. Any other text stays what it is: something the payer wrote."""
    _add(detail, "Refs/EndToEndId", "NOTPROVIDED")
    _add(detail, "AmtDtls/TxAmt/Amt", amount, Ccy=currency)
    if move["payer"]:
        parties = _add(detail, "RltdPties")
        _add(parties, "Dbtr/Nm", move["payer"])
        _account(parties, "DbtrAcct", move["payer"][:34], False)  # ISO allows 34 characters, a Stellar address has 56
    reference = creditor_reference(move["memo"])
    if move["memo"]:
        info = _add(detail, "RmtInf")
        _add(info, "Ustrd", reference or move["memo"])
        if reference:
            creditor = _add(info, "Strd/CdtrRefInf")
            _add(creditor, "Tp/CdOrPrtry/Cd", "SCOR")
            _add(creditor, "Ref", reference)


def _change(moves):
    return sum(m["cents"] if m["kind"] == "deposit" else -m["cents"] for m in moves)


def closes(opening, moves, closing):
    return opening + _change(moves) == closing


def bank_statement(number, account, currency, opening, closing, moves, made_at, network, company) -> bytes:
    """A camt.053 for one period. `opening` and `closing` are whole cents, `moves` come from `payment` and `deposit`,
    `network` names the ledger for the reader. Refuses when opening plus movements is not exactly the closing balance."""
    if not closes(opening, moves, closing):
        change = _change(moves)
        raise NotBalanced(f"Opening {money(opening)} plus movements {money(change)} is not closing {money(closing)}.")
    root, body = _document(CAMT, "BkToCstmrStmt")
    # The id follows from the content. Other content, also after our records were lost, always gets another id.
    name = (
        f"S{number}-"
        + _short_hash(json.dumps([company, number, opening, closing, made_at, [m["event"] for m in moves]]))[:24]
    )
    header = _add(body, "GrpHdr")
    _add(header, "MsgId", name)
    _add(header, "CreDtTm", made_at)
    statement = _add(body, "Stmt")
    _add(statement, "Id", name)
    _add(statement, "ElctrncSeqNb", number)
    _add(statement, "CreDtTm", made_at)
    own = _add(statement, "Acct")
    _add(own, "Id/IBAN", account)
    _add(own, "Ccy", currency)
    _balance(statement, "OPBD", opening, currency, moves[0]["at"][:10] if moves else made_at[:10])
    _balance(statement, "CLBD", closing, currency, made_at[:10])
    bookings = {}  # salaries of one batch are booked together, everything else alone
    for move in moves:
        bookings.setdefault((move["batch_id"], move["file_id"]) if move["salary"] else move["event"], []).append(move)
    for booked in bookings.values():
        if booked[0]["salary"]:
            _salaries(statement, booked, currency, network)
        else:
            _entry(statement, booked[0], currency, network)
    return _finish(root, CAMT)


def status_report(file, lines, made_at) -> bytes:
    """A pain.002 for one file: every line as settled, rejected or still pending, with the reason."""
    root, body = _document(PAIN2, "CstmrPmtStsRpt")
    header = _add(body, "GrpHdr")
    _add(header, "MsgId", f"STAT-{file['id']}-{''.join(c for c in made_at if c.isdigit())}")
    _add(header, "CreDtTm", made_at)
    group = _add(body, "OrgnlGrpInfAndSts")
    _add(group, "OrgnlMsgId", file["msg_id"])
    _add(group, "OrgnlMsgNmId", file["version"])
    whole = {}  # a line that was split here is still one line for the accounting system
    for line in lines:
        whole.setdefault(line["number"], []).append(line)
    results = {number: _joined(parts) for number, parts in whole.items()}
    states = {status for status, _ in results.values()}
    _add(group, "GrpSts", "RJCT" if file["state"] == "refused" else states.pop() if len(states) == 1 else "PART")
    if file["state"] == "refused":
        _reason(group, file["code"], file["reason"])
        return _finish(root, PAIN2)
    blocks = {}
    for number, parts in whole.items():
        line, (status, open_parts) = parts[0], results[number]
        block_id = line["payment_info_id"] or "NOTPROVIDED"
        if block_id not in blocks:
            blocks[block_id] = _add(body, "OrgnlPmtInfAndSts")
            _add(blocks[block_id], "OrgnlPmtInfId", block_id[:35])
        item = _add(blocks[block_id], "TxInfAndSts")
        _add(item, "StsId", f"{file['id']}-{line['number']}")
        _add(item, "OrgnlInstrId", (line["instruction_id"] or "")[:35])
        _add(item, "OrgnlEndToEndId", (line["end_to_end_id"] or "")[:35])
        _add(item, "TxSts", status)
        for part in open_parts:
            _reason(item, part["code"], f"{part['reference']}: {part['reason']}" if len(parts) > 1 else part["reason"])
        if line["tx"] and status == "ACSC":
            _add(item, "AcctSvcrRef", line["tx"][:35])
    return _finish(root, PAIN2)


def _joined(parts):
    """(status of the whole line, the parts that need a reason). Settled only when every part is paid."""
    states = {STATUS[p["state"]] for p in parts}
    return states.pop() if len(states) == 1 else "PDNG", [p for p in parts if p["state"] in ("held", "refused")]


def _reason(parent, code, text):
    info = _add(parent, "StsRsnInf")
    _add(info, "Rsn/Cd", code or "NARR")
    text = text or ""
    for start in range(0, len(text), 105):
        _add(info, "AddtlInf", text[start : start + 105])
