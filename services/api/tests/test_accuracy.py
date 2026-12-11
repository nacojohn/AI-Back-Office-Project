"""The accuracy report (docs/detection.md, batch 3d): flags scored against the answer key
by anomaly type, months 1 to 12 apart from 13 on, and decoys left alone."""

from datetime import UTC, date, datetime

import pytest

from app.db.models import AnomalyLabel, Flag, Job
from app.detection.accuracy import add_months, windows
from app.detection.catalog import CHECKS
from tests.fake_intuit import headers
from tests.test_detection import cache

JUL_3_2025 = date(2025, 7, 3)
AUG_10 = date(2026, 8, 10)


def label(
    db, txn_id, qbo_id, kind="anomaly", anomaly_type=None, related=(), note=None, qbo_type="Bill"
):
    db.add(
        AnomalyLabel(
            txn_id=txn_id,
            qbo_txn_type=qbo_type,
            qbo_txn_id=qbo_id,
            label=kind,
            anomaly_type=anomaly_type,
            related=[
                {"txn_id": f"KL-{r}", "qbo_txn_type": "Bill", "qbo_txn_id": r} for r in related
            ],
            notes=note,
        )
    )


def flag(db, rule_id, qbo_id, status="open", qbo_type="Bill"):
    db.add(
        Flag(
            rule_id=rule_id,
            qbo_txn_id=qbo_id,
            qbo_txn_type=qbo_type,
            severity=CHECKS[rule_id].severity,
            status=status,
            trigger="full_scan",
            details={},
            related_txn_ids=[],
        )
    )


@pytest.fixture
def book(sessions):
    """Month 1 is July 2025. In the test window (Aug 2026): a duplicate flagged on its
    original (a related row), a duplicate missed, a split flagged as split and as a spike,
    a dismissed same-person flag, a spike on a normal row, a flagged decoy and one left
    alone. In the tuning window: a found duplicate and a decoy."""
    with sessions() as db:
        cache(db, "Bill", "1", JUL_3_2025, "Midwest Paper", "100.00")
        cache(db, "Bill", "2", date(2025, 9, 1), "Midwest Paper", "4250.00")
        cache(db, "Bill", "3", date(2025, 9, 3), "Midwest Paper", "4250.00")
        cache(db, "Bill", "4", date(2025, 10, 1), "Coastal Insurance", "18000.00")
        for i in range(10, 21):
            cache(db, "Bill", str(i), AUG_10, "Vendor", f"{i}00.00")
        cache(db, "Bill", "30", date(2026, 12, 31), "Vendor", "77.00", deleted_at=datetime.now(UTC))

        label(db, "KL-3", "3", anomaly_type="duplicate_payment", related=["2"])
        label(db, "KL-4", "4", kind="decoy", note="Annual insurance premium")
        flag(db, "duplicate_payment", "3")

        label(db, "KL-11", "11", anomaly_type="duplicate_payment", related=["10"])
        flag(db, "duplicate_payment", "10")  # on the original: still a catch
        label(db, "KL-12", "12", anomaly_type="duplicate_payment", note="Missed one")
        label(db, "KL-13", "13", anomaly_type="split_under_limit")
        flag(db, "split_under_limit", "13")
        flag(db, "amount_spike", "13")  # right row, wrong type
        label(db, "KL-14", "14", anomaly_type="same_person")
        flag(db, "same_person", "14", status="dismissed")  # review status doesn't matter
        flag(db, "amount_spike", "15")  # a normal row
        label(db, "KL-16", "16", kind="decoy", note="Standing order")
        flag(db, "duplicate_payment", "16")
        flag(db, "round_amount", "16")
        label(db, "KL-17", "17", kind="decoy", note="Subscription")
        label(db, "KL-30", "30", anomaly_type="round_amount")  # deleted in QuickBooks
        db.commit()


def get(api, access="admin"):
    return api.get("/accuracy", headers=headers(access))


def check(window: dict, rule: str) -> dict:
    return next(c for c in window["checks"] if c["rule_id"] == rule)


def test_windows_are_months_1_to_12_and_13_on():
    tuning, test = windows(JUL_3_2025, date(2026, 12, 31))
    assert (tuning.first, tuning.last) == (date(2025, 7, 1), date(2026, 6, 30))
    assert (test.first, test.last) == (date(2026, 7, 1), date(2026, 12, 31))
    assert test.view(JUL_3_2025)["months"] == "13 to 18"
    assert [w.name for w in windows(JUL_3_2025, date(2026, 5, 1))] == ["tuning"]
    assert add_months(date(2025, 11, 20), 2) == date(2026, 1, 1)


def test_report_by_type_on_the_test_window(api, book):
    body = get(api).json()
    assert body["ready"] is True
    assert (body["start"], body["end"]) == ("2025-07-03", "2026-08-10")
    assert body["labels_not_cached"] == 1  # the deleted row
    tuning, test = body["windows"]
    assert (test["name"], test["months"]) == ("test", "13 to 14")

    dup = check(test, "duplicate_payment")
    assert (dup["planted"], dup["found"], dup["recall"]) == (2, 1, 0.5)
    assert dup["missed"] == [{"txn_id": "KL-12", "note": "Missed one"}]
    assert (dup["flags"], dup["right"], dup["on_decoy"], dup["precision"]) == (2, 1, 1, 0.5)
    assert dup["wrong"] == [{"txn_id": "KL-16", "on": "decoy", "note": "Standing order"}]

    spike = check(test, "amount_spike")
    assert (spike["planted"], spike["recall"]) == (0, None)
    assert (spike["flags"], spike["right"], spike["precision"]) == (2, 0, 0.0)
    assert (spike["on_other_anomaly"], spike["on_normal"]) == (1, 1)
    assert spike["wrong"] == [
        {"txn_id": "KL-13", "on": "anomaly", "type": "split_under_limit"},
        {"txn_id": "KL-15", "on": "normal"},
    ]

    assert check(test, "split_under_limit")["precision"] == 1.0
    assert check(test, "same_person")["found"] == 1  # dismissed, still raised
    assert check(test, "round_amount")["planted"] == 0  # its row is deleted
    unused = check(test, "budget_overrun")
    assert (unused["planted"], unused["flags"], unused["recall"], unused["precision"]) == (
        0,
        0,
        None,
        None,
    )

    assert test["total"] == {
        "planted": 4,
        "found": 3,
        "recall": 0.75,
        "flags": 7,
        "right": 3,
        "on_other_anomaly": 1,
        "on_decoy": 2,
        "on_normal": 1,
        "precision": 0.4286,
    }
    assert test["decoys"] == {
        "total": 2,
        "left_alone": 1,
        "share": 0.5,
        "flagged": [
            {
                "txn_id": "KL-16",
                "note": "Standing order",
                "rules": ["duplicate_payment", "round_amount"],
            }
        ],
    }

    # Months 1 to 12 are scored apart.
    assert check(tuning, "duplicate_payment")["recall"] == 1.0
    assert tuning["decoys"]["left_alone"] == 1


def test_last_scan_is_the_latest_finished_scan_job(api, book, sessions):
    assert get(api).json()["last_scan"] is None
    with sessions() as db:
        db.add(Job(kind="scan", status="done"))
        db.add(Job(kind="scan", status="failed"))
        db.commit()
    assert get(api).json()["last_scan"] is not None


def test_not_ready_without_an_answer_key_or_cache(api, sessions):
    body = get(api).json()
    assert body["ready"] is False
    assert "Sync first" in body["reason"]
    with sessions() as db:
        cache(db, "Bill", "1", AUG_10, "Vendor", "10.00")
        flag(db, "round_amount", "1")
        db.commit()
    body = get(api).json()
    assert (body["ready"], body["flags"], body["labels"]) == (False, 1, 0)
    assert "No answer key" in body["reason"]


def test_admin_only(api, book):
    assert get(api, "staff").status_code == 403
    assert get(api).status_code == 200
