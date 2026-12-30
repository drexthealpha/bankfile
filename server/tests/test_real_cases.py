"""Three public cases of 2026, played with made-up names.

A valve maker in Pune, April 2026: a false email gave new bank details for its supplier in China, and it paid the thief.
https://the420.in/pune-cyber-fraud-chinese-vendor-email-spoofing-money-recovery/

City of Sioux Falls, 23 December 2026: a vendor's bank details were changed by a false request, and the thief was paid.
https://www.siouxfalls.gov/news/2026/12/23/20261223-fraud

City Auditor of Richmond, May 2026: 50 invoices paid twice, 5,759,563.64 dollars. The report names the usual ways: an invoice
sent again, its number written a little differently, two records of one vendor, a payment made again after a void.
https://rva.gov/sites/default/files/2026-05/OCA%202026-09%20Continuous%20Monitoring%20-%20Duplicate%20Payments%205.11.26.pdf"""

from helpers import OTHER, STEEL, pain


def test_pune_and_sioux_falls_new_bank_details_of_a_known_vendor_get_no_money(service, people):
    before = service.ledger.balance()
    people.pay_file(pain([(STEEL, "Steel Ltd", "300.00", "INV-7")]))
    changed = service.files.upload("ana", "b.xml", pain([(OTHER, "Steel Ltd", "900.00", "INV-8")], msg="M2"))
    service.batches.send_ready(changed)
    service.recover()
    assert people.states(changed) == [("held", "supplier")]
    assert service.ledger.balance() == before - 300_00


def test_richmond_none_of_the_usual_ways_pays_an_invoice_twice(service, people):
    people.pay_file(pain([(STEEL, "Steel Ltd", "300.00", "INV-2026/0417")]))
    left = service.ledger.balance()
    ways = [
        (STEEL, "Steel Ltd", "300.00", "INV-2026/0417"),  # sent again, or made again after a void
        (STEEL, "Steel Ltd", "300.00", "2026-417"),  # written a little differently
        (OTHER, "Steel Limited", "300.00", "INV-2026/0417"),  # the vendor stands twice in the books
    ]
    for n, way in enumerate(ways):
        again = service.files.upload("ana", f"{n}.xml", pain([way], msg=f"A{n}"))
        service.batches.send_ready(again)
        service.recover()
        assert people.states(again)[0][0] == "held", way
    assert service.ledger.balance() == left
