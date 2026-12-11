"""The flags inbox (docs/detection.md, batch 3c): list, summary, one flag beside its
related records and SOP sections, confirm, dismiss and reopen."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.db.models import Flag, Job, QboTransaction, SopChunk, SopIndex
from app.detection.scan import scan
from tests.fake_intuit import headers
from tests.test_detection import cache, d


def add_index(db, sections: dict[tuple[str, int], str]) -> None:
    index = SopIndex(encoder="gemini-embedding-001", status="active", documents=[])
    db.add(index)
    db.flush()
    for (code, number), body in sections.items():
        db.add(
            SopChunk(
                index_id=index.id,
                doc_id=code,
                doc_title=f"{code} Policy",
                sop_code=code,
                doc_link=f"https://docs.example/{code}",
                section=f"Section {number}: Heading",
                content=body,
                embedding=[0.0] * 768,
            )
        )


@pytest.fixture
def inbox(sessions):
    """A paid original bill and an unpaid duplicate; an expense its enterer approved;
    a bill payment over $5,000 with one approver."""
    with sessions() as db:
        cache(
            db,
            "Bill",
            "1",
            d(11, 3),
            "Midwest Paper",
            "4250.00",
            doc_number="MPP-88412",
            due_date=d(12, 3),
            linked=[{"type": "BillPayment", "id": "7"}],
        )
        cache(
            db,
            "BillPayment",
            "7",
            d(12, 3),
            "Midwest Paper",
            "4250.00",
            payment_method="ACH",
            linked=[{"type": "Bill", "id": "1"}],
        )
        cache(
            db,
            "Bill",
            "2",
            d(11, 6),
            "Midwest Paper",
            "4250.00",
            doc_number="MPP-88412-A",
            due_date=date(2027, 1, 6),
        )
        cache(
            db,
            "Expense",
            "3",
            d(11, 4),
            "Paperclip",
            "88.10",
            category="Office Supplies",
            payment_method="Card",
            entered_by="Adaeze Okafor",
            approved_by=["Adaeze Okafor"],
            data={"Line": [{"Description": "Toner"}]},
        )
        cache(db, "Bill", "4", d(10, 1), "Northern", "7200.00", approved_by=["A", "B"])
        cache(
            db,
            "BillPayment",
            "8",
            d(10, 29),
            "Northern",
            "7200.00",
            approved_by=["Adaeze Okafor"],
            linked=[{"type": "Bill", "id": "4"}],
        )
        add_index(
            db,
            {
                ("FIN-02", 2): "Search for the same vendor and amount in the last 60 days.",
                ("FIN-01", 4): "The person who enters a transaction can never approve it.",
                ("FIN-01", 2): "Over $5,000: the Controller and the CEO.",
            },
        )
        db.commit()
    scan(sessions)


def flag_id(api, rule_id: str, status: str = "open") -> str:
    items = api.get("/flags", params={"status": status}, headers=headers()).json()["items"]
    return next(f["id"] for f in items if f["rule_id"] == rule_id)


def review(api, fid: str, action: str, note: str = "", access="staff"):
    return api.post(
        f"/flags/{fid}/review", json={"action": action, "note": note}, headers=headers(access)
    )


def test_open_flags_high_first_then_newest(api, inbox):
    page = api.get("/flags", headers=headers("staff")).json()
    assert page["counts"] == {"open": 3, "confirmed": 0, "dismissed": 0}
    assert page["total"] == 3 and page["page"] == 1
    assert [f["rule_id"] for f in page["items"]] == [
        "duplicate_payment",  # Nov 6
        "same_person",  # Nov 4
        "missing_approval",  # Oct 29
    ]
    dup = page["items"][0]
    assert dup["title"] == "Possible duplicate payment" and dup["severity"] == "high"
    assert dup["type"] == "Bill" and dup["txn_id"] == "KL-2" and dup["amount"] == "4250.00"
    assert dup["party"] == "Midwest Paper" and dup["sop"] == "FIN-02, Section 2"
    assert "3 days after MPP-88412" in dup["reason"]


def test_list_filters_and_pages(api, inbox):
    one = api.get("/flags", params={"page_size": 1, "page": 2}, headers=headers()).json()
    assert one["total"] == 3 and [f["rule_id"] for f in one["items"]] == ["same_person"]
    none = api.get("/flags", params={"severity": "low"}, headers=headers()).json()
    assert none["total"] == 0 and none["items"] == []
    assert api.get("/flags", params={"status": "closed"}, headers=headers()).status_code == 422


def test_a_flag_beside_its_related_records_and_sop_sections(api, inbox):
    got = api.get(f"/flags/{flag_id(api, 'duplicate_payment')}", headers=headers("staff")).json()
    assert got["method"] == "rule" and got["trigger"] == "full_scan"
    assert got["details"]["days_apart"] == 3
    flagged = got["record"]
    assert flagged["found"] and flagged["ref_no"] == "MPP-88412-A"
    assert flagged["state"] == "Unpaid · due Jan 6, 2027"
    [original] = got["related"]
    assert original["ref_no"] == "MPP-88412" and original["state"] == "Paid Dec 3, 2026 by ACH"
    assert original["entered_by"] == "Luis Ortega" and original["approved_by"] == ["Adaeze Okafor"]
    assert got["citations"] == [
        {
            "tag": "FIN-02 §2",
            "title": "FIN-02 Policy",
            "section": "Section 2: Heading",
            "text": "Search for the same vendor and amount in the last 60 days.",
            "link": "https://docs.example/FIN-02",
        }
    ]
    assert got["other_flags"] == [] and got["review_note"] is None and got["reviewed_by"] is None


def test_a_payment_shows_the_bill_it_pays_and_two_cited_sections(api, inbox):
    got = api.get(f"/flags/{flag_id(api, 'missing_approval')}", headers=headers()).json()
    assert got["record"]["state"] == "Pays bill KL-4"
    assert got["related"][0]["qbo_id"] == "4" and got["related"][0]["state"] == "Unpaid"
    # "FIN-01, Sections 2 and 5": section 5 isn't in this index, so it has no text.
    assert [(c["tag"], c["text"] is not None) for c in got["citations"]] == [
        ("FIN-01 §2", True),
        ("FIN-01 §5", False),
    ]


def test_an_expense_and_its_other_flags(api, sessions, inbox):
    with sessions() as db:
        db.add(
            Flag(
                rule_id="weekend_payment",
                qbo_txn_type="Purchase",
                qbo_txn_id="3",
                severity="medium",
                status="dismissed",
                trigger="full_scan",
                details={},
                related_txn_ids=[],
            )
        )
        db.commit()
    got = api.get(f"/flags/{flag_id(api, 'same_person')}", headers=headers()).json()
    assert got["record"]["state"] == "Paid by Card" and got["record"]["memo"] == "Toner"
    assert got["other_flags"] == [
        {
            "id": got["other_flags"][0]["id"],
            "title": "Weekend payment",
            "severity": "medium",
            "status": "dismissed",
        }
    ]


def test_a_related_record_no_longer_cached(api, sessions, inbox):
    with sessions() as db:
        flag = db.query(Flag).filter_by(rule_id="duplicate_payment").one()
        flag.related_txn_ids = [{"type": "Bill", "id": "99", "txn_id": "KL-99"}]
        db.commit()
        fid = str(flag.id)
    got = api.get(f"/flags/{fid}", headers=headers()).json()
    assert got["related"] == [
        {"qbo_type": "Bill", "qbo_id": "99", "type": "Bill", "found": False, "txn_id": "KL-99"}
    ]


def test_no_sop_index_still_names_the_section(api, sessions, inbox):
    with sessions() as db:
        db.query(SopChunk).delete()
        db.query(SopIndex).delete()
        db.commit()
    got = api.get(f"/flags/{flag_id(api, 'same_person')}", headers=headers()).json()
    assert got["citations"] == [
        {"tag": "FIN-01 §4", "title": None, "section": None, "text": None, "link": None}
    ]


def test_confirm_dismiss_and_reopen(api, sessions, inbox):
    reviewer = uuid4()
    with sessions() as db:
        db.execute(
            text("INSERT INTO users (id, full_name, email) VALUES (:id, 'Priya Raman', 'p@x.co')"),
            {"id": reviewer.hex},
        )
        db.commit()
    fid = flag_id(api, "duplicate_payment")
    who = {**headers("admin"), "X-User-Id": str(reviewer)}  # a High flag: Admin dismisses

    resp = api.post(f"/flags/{fid}/review", json={"action": "confirm"}, headers=who)
    got = resp.json()
    assert resp.status_code == 200 and got["status"] == "confirmed"
    assert got["reviewed_by"] == "Priya Raman" and got["reviewed_at"] and got["review_note"] is None

    resp = api.post(
        f"/flags/{fid}/review",
        json={"action": "dismiss", "note": "  Same invoice re-sent; credit memo asked  "},
        headers=who,
    )
    assert resp.json()["status"] == "dismissed"
    assert resp.json()["review_note"] == "Same invoice re-sent; credit memo asked"
    counts = api.get("/flags", headers=headers()).json()["counts"]
    assert counts == {"open": 2, "confirmed": 0, "dismissed": 1}

    got = review(api, fid, "reopen").json()
    assert got["status"] == "open" and got["reviewed_by"] is None and got["review_note"] is None
    with sessions() as db:
        flag = db.get(Flag, UUID(fid))
        assert flag.reviewed_at is None and flag.reviewed_by is None


def test_dismissing_needs_a_reason(api, inbox):
    fid = flag_id(api, "same_person")
    for note in ("", "   "):
        resp = review(api, fid, "dismiss", note, access="admin")
        assert resp.status_code == 422 and "reason" in resp.json()["detail"]
    assert review(api, fid, "dismiss", "x" * 1001, access="admin").status_code == 422
    assert review(api, fid, "close").status_code == 422
    assert api.get(f"/flags/{fid}", headers=headers()).json()["status"] == "open"


def test_a_dismissed_flag_stays_dismissed_after_the_next_scan(api, sessions, inbox):
    fid = flag_id(api, "same_person")
    review(api, fid, "dismiss", "Approved by the CEO afterwards", access="admin")
    scan(sessions)
    counts = api.get("/flags", headers=headers()).json()["counts"]
    assert counts == {"open": 2, "confirmed": 0, "dismissed": 1}


def test_unknown_flags(api, inbox):
    assert api.get(f"/flags/{uuid4()}", headers=headers()).status_code == 404
    assert review(api, str(uuid4()), "confirm").status_code == 404
    assert api.get("/flags/not-a-uuid", headers=headers()).status_code == 422


def test_summary(api, sessions, inbox):
    with sessions() as db:
        db.add(Job(kind="scan", status="done", message="6 transactions checked", result={}))
        db.commit()
    got = api.get("/flags/summary", headers=headers("staff")).json()
    assert got["counts"] == {"open": 3, "confirmed": 0, "dismissed": 0}
    assert got["open_by_severity"] == {"high": 3, "medium": 0, "low": 0}
    # Bill 2 is unpaid with an open High flag; the bill payment is not a bill.
    assert got["held_bills"] == 1
    assert got["cached"] == 6 and got["latest_scan"]["message"] == "6 transactions checked"
    review(api, flag_id(api, "duplicate_payment"), "confirm")
    assert api.get("/flags/summary", headers=headers()).json()["held_bills"] == 0


def test_summary_with_nothing_yet(api):
    got = api.get("/flags/summary", headers=headers()).json()
    assert got == {
        "counts": {"open": 0, "confirmed": 0, "dismissed": 0},
        "open_by_severity": {"high": 0, "medium": 0, "low": 0},
        "held_bills": 0,
        "cached": 0,
        "latest_scan": None,
    }


def test_amounts_are_strings_with_cents(api, sessions, inbox):
    with sessions() as db:
        cache(db, "Bill", "9", d(11, 9), "Midwest Paper", Decimal("4250"))
        db.commit()
    scan(sessions)
    items = api.get("/flags", headers=headers()).json()["items"]
    assert {f["amount"] for f in items if f["txn_id"] == "KL-9"} == {"4250.00"}


def test_only_an_admin_dismisses_a_high_flag(api, sessions, inbox):
    """FIN-10, Section 5: the Controller dismisses High flags; Admin stands in for it."""
    fid = flag_id(api, "duplicate_payment")
    resp = review(api, fid, "dismiss", "Looks fine", access="staff")
    assert resp.status_code == 403 and "Only an Admin" in resp.json()["detail"]
    assert api.get(f"/flags/{fid}", headers=headers()).json()["status"] == "open"

    assert review(api, fid, "confirm", access="staff").json()["status"] == "confirmed"
    assert review(api, fid, "reopen", access="staff").json()["status"] == "open"
    assert review(api, fid, "dismiss", "Same invoice", access="admin").json()["status"] == (
        "dismissed"
    )

    with sessions() as db:
        medium = Flag(
            rule_id="weekend_payment",
            qbo_txn_type="Purchase",
            qbo_txn_id="3",
            severity="medium",
            status="open",
            trigger="full_scan",
            details={},
            related_txn_ids=[],
        )
        db.add(medium)
        db.commit()
        medium_id = str(medium.id)
    got = review(api, medium_id, "dismiss", "Weekend delivery agreed", access="staff").json()
    assert got["status"] == "dismissed"


def test_a_bill_paid_by_check_is_paid_and_not_held(api, sessions, inbox):
    """QuickBooks names a bill's payment link BillPaymentCheck (or BillPaymentCreditCard);
    rows cached before sync renamed it must still read as paid (found in Phase 5)."""
    with sessions() as db:
        bill = db.get(QboTransaction, ("Bill", "2"))
        bill.linked = [{"type": "BillPaymentCheck", "id": "7"}]
        db.commit()
    fid = flag_id(api, "duplicate_payment")
    flagged = api.get(f"/flags/{fid}", headers=headers()).json()["record"]
    assert flagged["state"] == "Paid Dec 3, 2026 by ACH"
    assert api.get("/flags/summary", headers=headers()).json()["held_bills"] == 0
