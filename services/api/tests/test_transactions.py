"""The Transactions page's list (docs/upload.md, batch 2f): read from the cache only."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.db.models import Flag, QboTransaction
from tests.fake_intuit import headers


def add(db, qbo_type, qbo_id, day, party, amount, **extra):
    db.add(
        QboTransaction(
            qbo_type=qbo_type,
            qbo_id=qbo_id,
            txn_id=extra.pop("txn_id", f"KL-{qbo_id}"),
            txn_date=date(2026, 11, day),
            party_name=party,
            amount=Decimal(amount),
            approved_by=extra.pop("approved_by", []),
            linked=extra.pop("linked", []),
            data={},
            **extra,
        )
    )


@pytest.fixture
def cache(sessions):
    with sessions() as db:
        add(
            db,
            "Bill",
            "1",
            3,
            "Midwest Paper Products",
            "4250.00",
            doc_number="MPP-88412",
            category="Inventory Purchases",
            entered_by="Luis Ortega",
            approved_by=["Adaeze Okafor"],
        )
        add(
            db,
            "BillPayment",
            "2",
            20,
            "Midwest Paper Products",
            "4250.00",
            linked=[{"type": "Bill", "id": "1"}],
            payment_method="Check",
        )
        add(
            db,
            "Purchase",
            "1",
            4,
            "Tri-County Fleet Parts",
            "312.40",
            payment_method="Card",
            category="Vehicle Fuel and Maintenance",
        )
        add(db, "Invoice", "5", 4, "Riverside Unified Schools", "6840.00", doc_number="INV-10457")
        add(
            db, "Deposit", "6", 25, "Walk-in Counter Sales", "1210.55", deleted_at=datetime.now(UTC)
        )
        db.add(
            Flag(
                rule_id="weekend_payment",
                qbo_txn_type="Purchase",
                qbo_txn_id="1",
                severity="medium",
                status="open",
                trigger="full_scan",
                details={},
                related_txn_ids=[],
            )
        )
        db.add(
            Flag(
                rule_id="round_amount",
                qbo_txn_type="Invoice",
                qbo_txn_id="5",
                severity="low",
                status="dismissed",
                trigger="full_scan",
                details={},
                related_txn_ids=[],
            )
        )
        db.commit()


def listed(api, access="admin", **params) -> dict:
    resp = api.get("/transactions", params=params, headers=headers(access))
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_newest_first_without_deleted_rows(api, cache):
    got = listed(api, access="staff")
    assert got["total"] == 4 and (got["page"], got["page_size"]) == (1, 50)
    assert [i["txn_id"] for i in got["items"]] == ["KL-2", "KL-5", "KL-1", "KL-1"]
    bill = got["items"][3]
    assert bill == {
        "qbo_type": "Bill",
        "qbo_id": "1",
        "type": "Bill",
        "txn_id": "KL-1",
        "date": "2026-11-03",
        "party": "Midwest Paper Products",
        "category": "Inventory Purchases",
        "amount": "4250.00",
        "ref_no": "MPP-88412",
        "linked_refs": [],
        "payment_method": None,
        "entered_by": "Luis Ortega",
        "approved_by": ["Adaeze Okafor"],
        "flags": [],
    }


def test_payments_show_what_they_pay_and_open_flags_show(api, cache):
    items = {(i["qbo_type"], i["qbo_id"]): i for i in listed(api)["items"]}
    assert items[("BillPayment", "2")]["linked_refs"] == ["MPP-88412"]
    expense = items[("Purchase", "1")]
    assert expense["type"] == "Expense"
    assert [(f["rule_id"], f["severity"]) for f in expense["flags"]] == [
        ("weekend_payment", "medium")
    ]
    assert items[("Invoice", "5")]["flags"] == []  # dismissed


def test_filters(api, cache):
    assert [i["qbo_type"] for i in listed(api, type="Expense")["items"]] == ["Purchase"]
    assert listed(api, q="midwest")["total"] == 2
    assert [i["qbo_id"] for i in listed(api, q="INV-104")["items"]] == ["5"]
    assert listed(api, q="KL-2")["total"] == 1
    assert listed(api, q="100%")["total"] == 0  # % is a character, not a wildcard
    assert listed(api, date_from="2026-11-04", date_to="2026-11-19")["total"] == 2
    assert [i["qbo_type"] for i in listed(api, flagged="true")["items"]] == ["Purchase"]


def test_pages(api, cache):
    first, second = listed(api, page_size=3), listed(api, page_size=3, page=2)
    assert len(first["items"]) == 3 and len(second["items"]) == 1
    assert first["total"] == second["total"] == 4


def test_bad_parameters_are_refused(api):
    for params in ({"type": "Purchase"}, {"page": 0}, {"page_size": 500}, {"date_from": "11/4"}):
        assert api.get("/transactions", params=params, headers=headers()).status_code == 422


def test_empty_cache(api):
    assert listed(api) == {"items": [], "total": 0, "page": 1, "page_size": 50}
