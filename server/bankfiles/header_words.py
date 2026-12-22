"""The words that people write above the columns of a payment list, in several languages."""

import re

# fmt: off
# Header words that suggest a field, best first. Only suggestions: a person confirms them.
WORDS = {
    "supplier": (("iban", "creditor iban", "creditor account iban", "beneficiary iban", "supplier iban", "account number",
                  "beneficiary account number", "bank account number",
                  "bank account", "kontonummer", "rekeningnummer"),
                 ("supplier id", "vendor id", "supplier code", "vendor code", "supplier no", "vendor no", "supplier number",
                  "vendor number", "payee id", "recipient id", "beneficiary id", "wallet address", "receiver", "address",
                  "email", "recipient email", "contact email", "phone", "lieferantennummer", "code fournisseur")),
    "name": (("supplier name", "vendor name", "payee name", "beneficiary name", "creditor name", "recipient name",
              "supplier", "vendor", "payee", "beneficiary", "recipient", "contact name", "name", "lieferant", "fournisseur",
              "proveedor", "empfanger", "crediteur"),),
    "reference": (("invoice number", "invoice no", "invoice ref", "invoice reference", "invoice", "invoice bill number", "bill number", "bill no",
                   "supplier invoice number", "rechnungsnummer", "numero facture", "numero de facture", "factura",
                   "factuurnummer"),
                  ("reference", "reference number", "payment reference", "remittance information", "remittance", "document number",
                   "verwendungszweck", "ref")),
    "amount": (("amount", "payment amount", "payout amount", "amount paid", "amount to pay", "invoice amount", "betrag", "montant", "importe",
                "bedrag", "importo", "valor"), ("total", "open balance", "amount due")),
    "currency": (("currency", "currency code", "ccy", "payment currency", "payout currency", "wahrung", "devise", "moneda", "valuta"),),
    "date": (("payment date", "execution date", "requested execution date", "date paid", "paid at", "pay date"),
             ("date", "datum", "fecha", "data"), ("due date", "due at")),
}
TOTAL = re.compile(r"(?:(?:grand|sub|net|page|batch|report)[ -]?)?(?:totals?|totaux|summe|gesamt|gesamtsumme|totale|totaal|sum)"
                   r"(?: (?:for|amount|general|payments?|to pay)\b.*)?[:.]?", re.I)
# A row that says this about itself is not waiting for payment.
SETTLED = {"paid", "void", "voided", "cancelled", "canceled", "rejected", "draft", "deleted", "income", "received", "bezahlt",
           "storniert", "entwurf", "paye", "annule", "pagado", "anulado", "betaald", "pagato"}
