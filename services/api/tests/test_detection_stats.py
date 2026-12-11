"""Detection, batch 3b (docs/detection.md): the amount spike and the unusual
combination, on made-up rows."""

from datetime import timedelta

from app.detection.catalog import CHECKS
from app.detection.rows import Book
from app.detection.scan import all_checks, detect
from tests.test_detection import d, flagged, found, r

JAN_5 = d(1, 5)


def bills(party, n=10, base=800.0, start=JAN_5, step=7, kind="Bill", **kw):
    """Ordinary charges on weekdays, from 85% to 115% of the base."""
    out, day = [], start
    for i in range(n):
        while day.weekday() >= 5:
            day += timedelta(1)
        amount = base * (0.85 + ((i * 37) % 31) / 100)
        out.append(r(kind, day, party, f"{amount:.2f}", **kw))
        day += timedelta(step)
    return out


def test_all_eleven_checks_run():
    assert set(all_checks()) == set(CHECKS)


# ------------------------------------------------------------------ amount spike


def test_a_charge_three_times_the_usual_amount():
    rows = bills("Prairie Packaging")
    rows.append(r("Bill", d(6, 2), "Prairie Packaging", "3400.00", txn_id="SPIKE"))
    rows.append(r("Bill", d(6, 3), "Prairie Packaging", "2000.00"))  # 2.4 times
    hits = found("amount_spike", rows)
    assert [h.row.txn_id for h in hits] == ["SPIKE"]
    assert hits[0].details["ratio"] >= 3 and hits[0].details["z_score"] >= 3
    assert hits[0].details["history"] == 11
    assert "times Prairie Packaging's usual" in hits[0].reason


def test_payroll_bonus_has_a_high_z_score_but_is_not_a_spike():
    rows = [
        r("Expense", d(m, 15), "QuickBooks Payroll", f"{50000 + m * 40:.2f}", category="Payroll")
        for m in range(1, 12)
    ]
    rows.append(r("Expense", d(12, 15), "QuickBooks Payroll", "75210.00", category="Payroll"))
    assert flagged("amount_spike", rows) == []


def test_a_spike_on_amounts_that_never_vary():
    rows = [r("Expense", d(m, 3), "LedgerCloud", "275.00") for m in range(1, 9)]
    rows.append(r("Expense", d(9, 3), "LedgerCloud", "900.00", txn_id="SPIKE"))
    hits = found("amount_spike", rows)
    assert [h.row.txn_id for h in hits] == ["SPIKE"] and hits[0].details["z_score"] is None


def test_no_spike_without_six_other_charges():
    rows = bills("New Vendor", n=5)
    rows.append(r("Bill", d(6, 2), "New Vendor", "9000.00"))
    assert flagged("amount_spike", rows) == []


# --------------------------------------------------------------- unusual mix


def _company():
    """Eight vendors that send bills, one charged by card, about 90 charges."""
    rows = []
    for i, name in enumerate(("A", "B", "C", "D", "E", "F", "G", "H")):
        rows += bills(f"Vendor {name}", n=10, base=500.0 + 400 * i, start=d(1, 5 + i))
    rows += bills("Fuel", n=10, base=60.0, kind="Expense", method="Card", category="Utilities")
    return rows


def test_a_card_expense_from_a_vendor_that_sends_bills():
    rows = _company()
    rows.append(
        r(
            "Expense",
            d(6, 10),
            "Vendor C",
            "2700.00",
            method="Card",
            txn_id="ODD",
            category="Inventory Purchases",
        )
    )
    hits = found("unusual_combination", rows)
    assert [h.row.txn_id for h in hits] == ["ODD"]
    assert hits[0].details["score"] <= -0.75 and hits[0].details["other_type_share"] == 1.0
    assert hits[0].reason.startswith("A card expense from Vendor C, which otherwise sends bills")
    assert "times its usual" in hits[0].reason
    # Same cache, same flags: the forest has a fixed seed.
    assert [h.details["score"] for h in found("unusual_combination", rows)] == [
        hits[0].details["score"]
    ]


def test_ordinary_charges_are_left_alone():
    assert flagged("unusual_combination", _company()) == []


def test_no_forest_on_too_few_charges():
    rows = bills("Vendor A", n=10) + bills("Vendor B", n=10)
    rows.append(r("Expense", d(6, 10), "Vendor A", "1600.00", method="Card"))
    assert flagged("unusual_combination", rows) == []


def test_every_check_runs_in_a_scan():
    rows = _company()
    rows.append(r("Bill", d(6, 2), "Vendor A", "5600.37", txn_id="BIG"))
    checks = {h.check for h in detect(Book(rows)) if h.row.txn_id == "BIG"}
    assert "amount_spike" in checks and "missing_approval" in checks
