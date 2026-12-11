"""Detection, batch 3a (docs/detection.md): the nine rule checks on made-up rows, flags
saved without repeats, and the scan job and endpoint against the fake Intuit."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models import Flag, Job, QboTransaction
from app.detection.catalog import CHECKS, LIMITS
from app.detection.rows import Book, Row
from app.detection.rules.checks import RULES
from app.detection.scan import all_checks, detect, scan
from tests.fake_intuit import headers, save, tokens
from tests.test_sync import running
from tests.test_upload_write import write
from tests.test_uploads import all_types, row

QBO_TYPE = {"Expense": "Purchase"}
_ids = count(1)


def r(kind, when, party, amount, **kw) -> Row:
    n = next(_ids)
    return Row(
        qbo_type=QBO_TYPE.get(kind, kind),
        qbo_id=kw.pop("qbo_id", str(n)),
        kind=kind,
        txn_id=kw.pop("txn_id", f"KL-{n:06d}"),
        date=when,
        party=party,
        category=kw.pop("category", "Inventory Purchases" if kind != "Expense" else "Utilities"),
        amount=Decimal(amount),
        method=kw.pop("method", None),
        entered_by=kw.pop("entered_by", "Luis Ortega"),
        approved_by=tuple(kw.pop("approved_by", ("Adaeze Okafor",))),
        linked=tuple(kw.pop("linked", ())),
        **kw,
    )


def d(month: int, day: int, year: int = 2026) -> date:
    return date(year, month, day)


def found(check: str, rows: list[Row]) -> list:
    return list(all_checks()[check](Book(rows), LIMITS))


def flagged(check: str, rows: list[Row]) -> list[str]:
    return [h.row.txn_id for h in found(check, rows)]


JAN_5 = date(2026, 1, 5)


def history(party, n=6, start=JAN_5, step=7, amount="812.37", kind="Bill", **kw) -> list[Row]:
    """A vendor's ordinary charges, on weekdays and never round."""
    out, day = [], start
    for i in range(n):
        while day.weekday() >= 5:
            day += timedelta(1)
        out.append(r(kind, day, party, Decimal(amount) + i, **kw))
        day += timedelta(step)
    return out


# ------------------------------------------------------------------ the catalog


def test_every_check_has_a_title_severity_and_sop_section():
    assert len(CHECKS) == 11
    assert set(RULES) <= set(CHECKS)
    for check in CHECKS.values():
        assert check.title and check.severity in ("low", "medium", "high") and check.sop


# ------------------------------------------------------------- duplicate payment


def test_same_vendor_and_amount_within_7_days_is_a_duplicate():
    orig = r("Bill", d(11, 3), "Midwest Paper", "4250.00", doc_number="MPP-88412", txn_id="A")
    dup = r("Bill", d(11, 6), "Midwest Paper", "4250.00", doc_number="MPP-88412-A", txn_id="B")
    hits = found("duplicate_payment", [dup, orig])
    assert [h.row.txn_id for h in hits] == ["B"]
    assert hits[0].related == [orig] and hits[0].details["days_apart"] == 3
    assert "3 days after MPP-88412" in hits[0].reason


def test_not_duplicates_further_apart_other_amounts_or_types():
    rows = [
        r("Bill", d(11, 3), "Midwest Paper", "4250.00"),
        r("Bill", d(11, 11), "Midwest Paper", "4250.00"),  # 8 days later
        r("Bill", d(11, 12), "Midwest Paper", "4250.01"),
        r("Expense", d(11, 12), "Midwest Paper", "4250.01"),  # a bill and a card charge
        r("BillPayment", d(11, 13), "Midwest Paper", "4250.00"),  # pays the bill
        r("Bill", d(11, 4), "Other Vendor", "4250.00"),
    ]
    assert flagged("duplicate_payment", rows) == []


def test_a_standing_order_every_14_days_is_not_a_duplicate():
    rows = [r("Bill", d(1, 1) + timedelta(14 * i), "Standing", "1180.40") for i in range(6)]
    assert flagged("duplicate_payment", rows) == []


# ------------------------------------------------------------------- splitting


def test_charges_just_under_the_limit_within_7_days_are_a_split():
    a = r("Bill", d(3, 4), "Tri-County", "4880.00", txn_id="A")
    b = r("Bill", d(3, 4), "Tri-County", "4710.25", txn_id="B")
    c = r("Bill", d(3, 9), "Tri-County", "4999.99", txn_id="C")
    hits = found("split_under_limit", [a, b, c])
    assert sorted(h.row.txn_id for h in hits) == ["A", "B", "C"]
    assert hits[0].details == {"total": "14590.24", "count": 3}
    assert "need" in hits[0].reason


def test_not_a_split_when_alone_apart_or_not_near_the_limit():
    rows = [
        r("Bill", d(3, 4), "Tri-County", "4880.00"),
        r("Bill", d(3, 12), "Tri-County", "4600.00"),  # 8 days later
        r("Bill", d(3, 4), "Tri-County", "3000.00"),  # under the band
        r("Bill", d(3, 4), "Other", "4800.00"),
        r("BillPayment", d(3, 5), "Tri-County", "4880.00"),  # a payment, not a charge
    ]
    assert flagged("split_under_limit", rows) == []


# ------------------------------------------------------------------- approvals


def test_missing_or_single_approval_over_the_limit():
    bill = r("Bill", d(5, 1), "Northern", "7200.00", approved_by=("Adaeze Okafor", "D. Whitaker"))
    pay = r(
        "BillPayment",
        d(5, 7),
        "Northern",
        "7200.00",
        approved_by=("Adaeze Okafor",),
        linked=(("Bill", bill.qbo_id),),
        txn_id="PAY",
    )
    twice = r("Expense", d(5, 8), "X", "6000.00", approved_by=("A. B", "A. B"), txn_id="TWICE")
    none = r("Expense", d(5, 8), "X", "12.00", approved_by=(), txn_id="NONE")
    fine = r("Expense", d(5, 8), "X", "900.00", approved_by=("Marcus Bello",))
    invoice = r("Invoice", d(5, 8), "Customer", "9000.00", approved_by=())
    hits = {
        h.row.txn_id: h for h in found("missing_approval", [bill, pay, twice, none, fine, invoice])
    }
    assert sorted(hits) == ["NONE", "PAY", "TWICE"]
    assert hits["PAY"].related == [bill] and "only Adaeze Okafor" in hits["PAY"].reason
    assert "no approver" in hits["NONE"].reason


def test_same_person_entered_and_approved():
    rows = [
        r(
            "Expense",
            d(5, 8),
            "Paperclip",
            "88.10",
            entered_by="Adaeze Okafor",
            approved_by=("Adaeze Okafor",),
            txn_id="SAME",
        ),
        r(
            "Expense",
            d(5, 8),
            "Payroll",
            "50000.00",
            entered_by="Grace Kim",
            approved_by=("Adaeze Okafor", "Grace Kim"),
            txn_id="PAYROLL",
        ),
        r("Bill", d(5, 8), "Paperclip", "88.10", entered_by="Luis Ortega"),
        r(
            "Invoice",
            d(5, 8),
            "Customer",
            "88.10",
            entered_by="Priya Raman",
            approved_by=("Priya Raman",),
        ),
    ]
    assert sorted(flagged("same_person", rows)) == ["PAYROLL", "SAME"]


# ------------------------------------------------------------------- new vendor


def _company() -> list[Row]:
    """Two vendors there from the start; amounts from $812 to $20,000."""
    rows = history("Midwest Paper", n=30, start=d(1, 2), step=3)
    rows += history("Northern Tissue", n=10, start=d(1, 2), step=9, amount="20000.00")
    return rows


def test_a_new_vendors_large_first_charge():
    rows = _company()
    rows.append(r("Bill", d(4, 1), "Brightline", "21000.00", txn_id="NEW"))
    rows.append(r("Bill", d(4, 20), "Brightline", "21000.50"))  # its second: not first
    rows.append(r("Bill", d(4, 2), "Small New", "900.00"))
    hits = found("new_vendor_large", rows)
    assert [h.row.txn_id for h in hits] == ["NEW"]
    assert "W-9" in hits[0].reason


def test_not_new_when_there_from_the_start_or_under_a_contract():
    rows = _company()
    rows.append(r("Bill", d(1, 20), "Early Vendor", "25000.00"))  # within 28 days of the start
    rows.append(r("Bill", d(3, 2), "Great Lakes Mutual", "18600.00", category="Insurance"))
    assert flagged("new_vendor_large", rows) == []


# ------------------------------------------------------------------ weekends


def test_bill_payments_at_weekends_and_weekday_vendors_charged_at_weekends():
    bill = r("Bill", d(3, 2), "Summit", "2763.62")
    pay = r(
        "BillPayment", d(3, 7), "Summit", "2763.62", linked=(("Bill", bill.qbo_id),), txn_id="PAY"
    )  # a Saturday
    office = history("Paperclip", kind="Expense", category="Office Supplies")
    sunday = r("Expense", d(5, 10), "Paperclip", "128.15", category="Office Supplies", txn_id="SUN")
    hits = {h.row.txn_id: h for h in found("weekend_payment", [bill, pay, *office, sunday])}
    assert sorted(hits) == ["PAY", "SUN"]
    assert hits["PAY"].related == [bill] and "Saturday" in hits["PAY"].reason
    assert "other 6 charges were all on weekdays" in hits["SUN"].reason


def test_weekend_charges_allowed_for_weekend_vendors_or_thin_history():
    fuel = history("Lincolnway Fuel", kind="Expense", n=6)
    fuel += [r("Expense", d(2, 7) + timedelta(7 * i), "Lincolnway Fuel", "61.20") for i in range(3)]
    thin = history("New Shop", kind="Expense", n=3)
    thin.append(r("Expense", d(6, 6), "New Shop", "40.00"))
    assert flagged("weekend_payment", fuel + thin) == []


def test_a_vendor_planted_twice_is_still_weekday_only():
    rows = history("Tri-County", kind="Expense", n=20, step=3)
    rows += [
        r("Expense", d(5, 9), "Tri-County", "435.42", txn_id="A"),
        r("Expense", d(7, 12), "Tri-County", "509.84", txn_id="B"),
    ]
    assert flagged("weekend_payment", rows) == ["A", "B"]


# --------------------------------------------------------------- round amounts


def test_a_round_amount_from_a_vendor_that_never_bills_round_numbers():
    rows = history("Lakeside Safety", n=10)
    rows.append(r("Bill", d(4, 1), "Lakeside Safety", "2000.00", txn_id="ROUND"))
    rows.append(r("Bill", d(4, 2), "Lakeside Safety", "900.00"))  # under $1,000
    hits = found("round_amount", rows)
    assert [h.row.txn_id for h in hits] == ["ROUND"]
    assert "never" not in hits[0].reason and "were not round" in hits[0].reason


def test_round_amounts_from_round_billers_are_normal():
    rent = [
        r("Bill", d(m, 1), "Ironwood Properties", "12500.00", category="Rent") for m in range(1, 9)
    ]
    assert flagged("round_amount", rent) == []


# ------------------------------------------------------------ payment with no bill


def test_payments_that_pay_no_bill():
    bill = r("Bill", d(6, 1), "Crossroads", "1200.00")
    paid = r("BillPayment", d(6, 4), "Crossroads", "1200.00", linked=(("Bill", bill.qbo_id),))
    orphan = r("BillPayment", d(6, 4), "Crossroads", "800.00", txn_id="ORPHAN")
    written = r(
        "Expense", d(6, 4), "Crossroads", "640.00", memo="Payment for CFL-55120", txn_id="WRITTEN"
    )
    card = r("Expense", d(6, 4), "Crossroads", "64.00", memo="Fuel")
    hits = found("payment_no_bill", [bill, paid, orphan, written, card])
    assert [h.row.txn_id for h in hits] == ["ORPHAN", "WRITTEN"]
    assert "(Payment for CFL-55120)" in hits[1].reason


# --------------------------------------------------------------------- budgets


def test_the_charge_that_takes_a_category_over_budget():
    office = {"category": "Office Supplies"}
    rows = [
        r("Expense", d(4, 2), "Paperclip", "500.00", **office),
        r("Expense", d(4, 10), "Paperclip", "250.00", **office),
        r("Expense", d(4, 28), "Paperclip", "100.00", txn_id="OVER", **office),
        r("Expense", d(4, 29), "Paperclip", "20.00", **office),
        r("Expense", d(5, 2), "Paperclip", "700.00", **office),  # next month starts again
        r("Expense", d(4, 3), "Paperclip", "500.00", memo="Payment for P-1", **office),
        r("Expense", d(4, 15), "QuickBooks Payroll", "50000.00", category="Payroll"),
    ]
    hits = found("budget_overrun", rows)
    assert [h.row.txn_id for h in hits] == ["OVER"]
    assert hits[0].severity is None
    assert hits[0].details["month_to_date"] == "850.00"
    assert hits[0].details["month_total"] == "870.00"
    assert "$800.00 monthly budget" in hits[0].reason


def test_over_125_percent_is_high():
    rows = [r("Expense", d(4, 2), "Ad Agency", "2600.00", category="Marketing")]
    assert found("budget_overrun", rows)[0].severity == "high"


# ------------------------------------------------------------- flags in the db


def cache(db, kind, qbo_id, when, party, amount, **kw):
    db.add(
        QboTransaction(
            qbo_type=QBO_TYPE.get(kind, kind),
            qbo_id=qbo_id,
            txn_id=kw.pop("txn_id", f"KL-{qbo_id}"),
            txn_date=when,
            party_type="Vendor",
            party_name=party,
            amount=Decimal(amount),
            category=kw.pop("category", "Inventory Purchases"),
            entered_by=kw.pop("entered_by", "Luis Ortega"),
            approved_by=kw.pop("approved_by", ["Adaeze Okafor"]),
            linked=kw.pop("linked", []),
            data=kw.pop("data", {}),
            **kw,
        )
    )


@pytest.fixture
def seeded(sessions):
    with sessions() as db:
        cache(db, "Bill", "1", d(11, 3), "Midwest Paper", "4250.00", doc_number="MPP-88412")
        cache(db, "Bill", "2", d(11, 6), "Midwest Paper", "4250.00", doc_number="MPP-88412-A")
        # Purchase 1 shares its Id with Bill 1: Ids are unique per type only.
        cache(
            db,
            "Expense",
            "1",
            d(11, 4),
            "Paperclip",
            "88.10",
            category="Office Supplies",
            entered_by="Adaeze Okafor",
            approved_by=["Adaeze Okafor"],
        )
        cache(
            db,
            "BillPayment",
            "3",
            d(11, 7),
            "Midwest Paper",
            "4250.00",
            approved_by=[],
            deleted_at=datetime.now(UTC),
        )  # deleted in QuickBooks: not checked
        db.commit()


def flags(sessions) -> list[Flag]:
    with sessions() as db:
        rows = db.scalars(select(Flag).order_by(Flag.rule_id)).all()
        for f in rows:
            db.expunge(f)
        return rows


def test_a_scan_saves_each_finding_once(sessions, seeded):
    outcome = scan(sessions)
    assert outcome.checked == 3 and outcome.found == 2 and outcome.already == 0
    saved = {(f.rule_id, f.qbo_txn_type, f.qbo_txn_id): f for f in flags(sessions)}
    assert set(saved) == {("duplicate_payment", "Bill", "2"), ("same_person", "Purchase", "1")}

    dup = saved[("duplicate_payment", "Bill", "2")]
    assert dup.severity == "high" and dup.status == "open" and dup.trigger == "full_scan"
    assert dup.sop_citation == "FIN-02, Section 2"
    assert dup.related_txn_ids == [{"type": "Bill", "id": "1", "txn_id": "KL-1"}]
    assert dup.details["title"] == "Possible duplicate payment"
    assert dup.details["txn_id"] == "KL-2" and dup.details["amount"] == "4250.00"
    assert dup.details["party"] == "Midwest Paper" and dup.details["date"] == "2026-11-06"
    assert outcome.summary() == "3 transactions checked, 2 new flags (2 High)."

    again = scan(sessions)
    assert sum(again.new.values()) == 0 and again.already == 2
    assert again.summary() == "3 transactions checked, no new flags; 2 already flagged."
    assert len(flags(sessions)) == 2


def test_a_dismissed_flag_is_not_raised_again(sessions, seeded):
    scan(sessions)
    with sessions() as db:
        for f in db.scalars(select(Flag)):
            f.status = "dismissed"
            f.dismiss_reason = "Checked: allowed"
        db.commit()
    assert sum(scan(sessions).new.values()) == 0
    assert {f.status for f in flags(sessions)} == {"dismissed"}


def test_a_new_finding_is_added_beside_old_ones(sessions, seeded):
    scan(sessions)
    with sessions() as db:
        cache(db, "Bill", "9", d(11, 9), "Midwest Paper", "4250.00")
        db.commit()
    outcome = scan(sessions)
    assert dict(outcome.new) == {"duplicate_payment": 1} and outcome.already == 2


def test_one_flag_per_check_and_transaction():
    rows = [r("BillPayment", d(3, 7), "Summit", "6000.00", approved_by=())]
    hits = detect(Book(rows))
    assert sorted(h.check for h in hits) == [
        "missing_approval",
        "payment_no_bill",
        "weekend_payment",
    ]


# ------------------------------------------------------------ the job and endpoint


def test_scan_syncs_first_then_flags(api, sessions, http):
    save(sessions, tokens())
    write(
        http,
        [
            *all_types(),
            row(
                "Expense",
                txn_id="KL-9",
                date="2026-11-10",
                amount="96.15",
                entered_by="Marcus Bello",
            ),
        ],
    )
    resp = api.post("/scan", headers=headers("staff"))
    assert resp.status_code == 202, resp.text
    job = api.get(f"/scan/jobs/{resp.json()['id']}", headers=headers("staff")).json()
    assert job["status"] == "done", job
    assert job["result"]["sync"]["mode"] == "full" and job["result"]["checked"] == 7
    assert job["result"]["new_by_check"] == {"same_person": 1}
    assert job["message"] == "7 transactions checked, 1 new flag (1 High)."
    assert api.get("/scan/jobs/latest", headers=headers()).json()["id"] == job["id"]
    [flag] = flags(sessions)
    assert flag.rule_id == "same_person" and flag.details["txn_id"] == "KL-9"

    second = api.post("/scan", headers=headers()).json()
    done = api.get(f"/scan/jobs/{second['id']}", headers=headers()).json()
    assert done["result"]["sync"]["mode"] == "changes" and done["result"]["new"] == 0


def test_scan_needs_a_connection(api):
    resp = api.post("/scan", headers=headers())
    assert resp.status_code == 409 and "not connected" in resp.json()["detail"]


@pytest.mark.parametrize(
    ("kind", "message"),
    [
        ("scan", "A scan is already"),
        ("sync", "A sync is already"),
        ("upload", "An upload is still"),
        ("reset", "A reset is running"),
    ],
)
def test_one_scan_at_a_time_and_never_beside_a_sync_upload_or_reset(api, sessions, kind, message):
    save(sessions, tokens())
    running(sessions, kind)
    resp = api.post("/scan", headers=headers())
    assert resp.status_code == 409 and resp.json()["detail"].startswith(message)


def test_no_sync_or_reset_while_a_scan_runs(api, sessions):
    save(sessions, tokens())
    scanning = running(sessions, "scan")
    for resp in (
        api.post("/sync", headers=headers()),
        api.post("/reset", json={"confirm": "CLEAR"}, headers=headers()),
    ):
        assert resp.status_code == 409 and resp.json()["detail"].startswith("A scan is already")
    with sessions() as db:  # a scan that stopped reporting is released
        db.get(Job, scanning.id).updated_at = datetime.now(UTC) - timedelta(minutes=30)
        db.commit()
    assert api.post("/scan", headers=headers()).status_code == 202
    with sessions() as db:
        assert "scan stopped" in db.get(Job, scanning.id).message


def test_scan_job_fails_cleanly_when_disconnected(sessions, http):
    from app.detection.scan import new_job, run_scan
    from tests.fake_intuit import SETTINGS

    with sessions() as db:
        job_id = new_job(db, None).id
    run_scan(job_id, sessions, SETTINGS, http)
    with sessions() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and "not connected" in job.message


def test_scan_job_lookups(api, sessions):
    assert api.get(f"/scan/jobs/{uuid4()}", headers=headers()).status_code == 404
    sync = running(sessions, "sync")
    assert api.get(f"/scan/jobs/{sync.id}", headers=headers()).status_code == 404
    assert api.get("/scan/jobs/latest", headers=headers()).json() is None
