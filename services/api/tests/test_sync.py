"""Reading QuickBooks back into the cache (docs/upload.md, batch 2f), against the fake
Intuit. Nothing here touches a real QuickBooks company."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models import Job, QboConnection, QboTransaction
from app.qbo import connection
from app.qbo import sync as sync_module
from app.qbo.sync import Syncer, parse_note, run_sync
from app.uploads.reset import run_reset
from tests.fake_intuit import SETTINGS, headers, make_client, save, tokens
from tests.test_upload_write import by_note, new_job, post_write, write
from tests.test_uploads import all_types, row, to_csv


def sync(sessions, http, full=False):
    return Syncer(make_client(http), sessions).run(full)


def cached(sessions, entity: str, qbo_id: str) -> QboTransaction:
    with sessions() as db:
        found = db.get(QboTransaction, (entity, qbo_id))
        assert found is not None, f"{entity} {qbo_id} not cached"
        db.expunge(found)
        return found


def live(sessions) -> int:
    with sessions() as db:
        return len(
            db.scalars(select(QboTransaction).where(QboTransaction.deleted_at.is_(None))).all()
        )


def cursor(sessions) -> datetime | None:
    with sessions() as db:
        value = db.get(QboConnection, 1).synced_through
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def set_cursor(sessions, value) -> None:
    with sessions() as db:
        db.get(QboConnection, 1).synced_through = value
        db.commit()


def calls(intuit, since: int, resource: str) -> int:
    return sum(1 for r in intuit.requests[since:] if r.url.path.endswith("/" + resource))


@pytest.fixture
def uploaded(sessions, http, intuit):
    """A connection and one row of each type in the fake QuickBooks."""
    save(sessions, tokens())
    write(http, all_types())
    return intuit


# Reading a record


def test_private_note_fields():
    assert parse_note("TXN_ID: KL-1 | ENTERED_BY: Luis Ortega | APPROVED_BY: A B; C D") == (
        "KL-1",
        "Luis Ortega",
        ["A B", "C D"],
    )
    assert parse_note("TXN_ID: KL-2 | ENTERED_BY: Priya Raman") == ("KL-2", "Priya Raman", [])
    assert parse_note("Sample data from the sandbox") == (None, None, [])
    assert parse_note(None) == (None, None, [])


def test_first_sync_is_a_full_load_of_every_type(sessions, http, uploaded):
    started = datetime.now(UTC)
    outcome = sync(sessions, http)
    assert (outcome.mode, outcome.reason) == ("full", "first")
    assert sum(outcome.added.values()) == 6 and outcome.cached == 6
    assert set(outcome.added) == {
        "Bill",
        "BillPayment",
        "Purchase",
        "Invoice",
        "Payment",
        "Deposit",
    }
    # The next sync starts a little before this one did.
    assert started - timedelta(minutes=6) < cursor(sessions) < started

    bill = cached(sessions, "Bill", by_note(uploaded, "Bill", "KL-000101")["Id"])
    assert bill.txn_id == "KL-000101" and bill.txn_date == date(2026, 11, 3)
    assert bill.due_date == date(2026, 12, 3) and bill.doc_number == "MPP-88412"
    assert (bill.party_type, bill.party_name) == ("Vendor", "Midwest Paper Products")
    assert bill.category == "Inventory Purchases" and bill.amount == Decimal("4250.00")
    assert bill.entered_by == "Luis Ortega" and bill.approved_by == ["Adaeze Okafor"]
    assert bill.data["DocNumber"] == "MPP-88412" and bill.qbo_updated_at is not None

    paid = cached(sessions, "BillPayment", by_note(uploaded, "BillPayment", "KL-000103")["Id"])
    assert paid.linked == [{"type": "Bill", "id": bill.qbo_id}]
    assert paid.payment_method == "Check" and paid.category is None

    expense = cached(sessions, "Purchase", by_note(uploaded, "Purchase", "KL-000104")["Id"])
    assert (expense.party_name, expense.payment_method) == ("Tri-County Fleet Parts", "Card")
    assert expense.category == "Vehicle Fuel and Maintenance"

    invoice = by_note(uploaded, "Invoice", "KL-000105")
    received = cached(sessions, "Payment", by_note(uploaded, "Payment", "KL-000106")["Id"])
    assert received.linked == [{"type": "Invoice", "id": invoice["Id"]}]
    assert (received.party_type, received.party_name) == ("Customer", "Riverside Unified Schools")

    deposit = cached(sessions, "Deposit", by_note(uploaded, "Deposit", "KL-000107")["Id"])
    assert (deposit.party_type, deposit.party_name) == ("Customer", "Walk-in Counter Sales")
    assert deposit.amount == Decimal("1210.55")


def test_a_second_sync_reads_changes_only_and_finds_none(sessions, http, uploaded):
    sync(sessions, http)
    before = len(uploaded.requests)
    outcome = sync(sessions, http)
    assert outcome.mode == "changes" and outcome.changed == 0
    assert outcome.summary() == "No changes since the last sync."
    assert calls(uploaded, before, "cdc") == 1 and calls(uploaded, before, "query") == 0
    assert live(sessions) == 6


def test_changes_are_added_updated_and_deleted(sessions, http, uploaded):
    sync(sessions, http)
    write(http, [row("Bill", txn_id="KL-000200", ref_no="MPP-90001")])
    bill = by_note(uploaded, "Bill", "KL-000101")
    uploaded.touch("Bill", bill["Id"], DocNumber="MPP-88412-A")
    deposit = by_note(uploaded, "Deposit", "KL-000107")
    assert uploaded.delete("Deposit", deposit) is None

    outcome = sync(sessions, http)
    assert outcome.mode == "changes"
    assert (outcome.added["Bill"], outcome.updated["Bill"], outcome.deleted["Deposit"]) == (1, 1, 1)
    assert outcome.summary() == "1 added, 1 changed, 1 deleted."
    assert cached(sessions, "Bill", bill["Id"]).doc_number == "MPP-88412-A"
    gone = cached(sessions, "Deposit", deposit["Id"])
    assert gone.deleted_at is not None and gone.txn_id == "KL-000107"  # kept, marked
    assert live(sessions) == 6


def test_a_sync_over_29_days_old_is_a_full_load(sessions, http, uploaded):
    sync(sessions, http)
    set_cursor(sessions, datetime.now(UTC) - timedelta(days=40))
    before = len(uploaded.requests)
    outcome = sync(sessions, http)
    assert (outcome.mode, outcome.reason) == ("full", "stale")
    assert calls(uploaded, before, "cdc") == 0  # QuickBooks would refuse that far back
    assert outcome.unchanged == 6 and outcome.changed == 0


def test_more_changes_than_one_answer_holds_is_a_full_load(sessions, http, uploaded, monkeypatch):
    sync(sessions, http)
    monkeypatch.setattr(sync_module, "CDC_LIMIT", 2)
    uploaded.cdc_limit = 2
    write(http, [row("Bill", txn_id=f"KL-0003{i}", ref_no=f"MPP-3{i}") for i in range(3)])
    outcome = sync(sessions, http)
    assert (outcome.mode, outcome.reason) == ("full", "too_many")
    assert outcome.added["Bill"] == 3 and live(sessions) == 9


def test_a_full_load_marks_what_quickbooks_no_longer_has(sessions, http, uploaded):
    sync(sessions, http)
    expense = by_note(uploaded, "Purchase", "KL-000104")
    uploaded.store["Purchase"].remove(expense)  # gone, with no change record left
    outcome = sync(sessions, http, full=True)
    assert (outcome.mode, outcome.reason) == ("full", "asked")
    assert outcome.deleted["Purchase"] == 1 and outcome.cached == 5
    assert cached(sessions, "Purchase", expense["Id"]).deleted_at is not None


def test_sync_only_reads_quickbooks(sessions, http, uploaded):
    before = len(uploaded.requests)
    sync(sessions, http)
    sync(sessions, http, full=True)
    sync(sessions, http)
    assert {r.method for r in uploaded.requests[before:]} == {"GET"}


def test_sync_needs_a_connection(sessions, http):
    with pytest.raises(connection.NotConnected):
        sync(sessions, http)


# Clearing the cache


def test_reset_clears_the_cache_and_the_next_sync_is_full(sessions, http, uploaded):
    sync(sessions, http)
    job = new_job(sessions, 0)
    run_reset(job.id, sessions, SETTINGS, http)
    with sessions() as db:
        assert db.get(Job, job.id).result["cached_deleted"] == 6
    assert live(sessions) == 0 and cursor(sessions) is None
    outcome = sync(sessions, http)
    assert outcome.reason == "first" and outcome.cached == 0


def test_connecting_another_company_clears_the_cache(sessions, http, uploaded):
    sync(sessions, http)
    with sessions() as db:  # the same company again: kept
        connection.save(
            db,
            SETTINGS,
            realm_id=connection.load(db).realm_id,
            company_name="Sandbox Co",
            tokens=tokens(),
            connected_by=None,
        )
        db.commit()
    assert live(sessions) == 6 and cursor(sessions) is not None
    with sessions() as db:
        connection.save(
            db, SETTINGS, realm_id="111", company_name="Other", tokens=tokens(), connected_by=None
        )
        db.commit()
    assert live(sessions) == 0 and cursor(sessions) is None


def test_disconnecting_then_connecting_starts_over(sessions, http, uploaded):
    sync(sessions, http)
    with sessions() as db:
        connection.remove(db)
        db.commit()
    save(sessions, tokens())
    assert live(sessions) == 0 and cursor(sessions) is None


# The job


def sync_job(sessions) -> Job:
    with sessions() as db:
        job = sync_module.new_job(db, None)
        db.refresh(job)
        db.expunge(job)
        return job


def test_job_records_the_outcome(sessions, http, uploaded):
    job = sync_job(sessions)
    run_sync(job.id, sessions, SETTINGS, http)
    with sessions() as db:
        done = db.get(Job, job.id)
        assert done.status == "done", done.message
        assert done.message == "Full load (first sync): 6 transactions cached."
        assert (done.progress_done, done.progress_total) == (6, 6)
        assert done.result["mode"] == "full" and done.result["added"] == 6


def test_job_fails_cleanly_when_not_connected(sessions, http):
    job = sync_job(sessions)
    run_sync(job.id, sessions, SETTINGS, http)
    with sessions() as db:
        failed = db.get(Job, job.id)
        assert failed.status == "failed" and "not connected" in failed.message


# Endpoints


def running(sessions, kind: str) -> Job:
    with sessions() as db:
        job = Job(kind=kind, status="running", progress_total=1, result={})
        db.add(job)
        db.commit()
        db.refresh(job)
        return job


def test_staff_can_sync_and_see_the_status(api, sessions, http, uploaded):
    resp = api.post("/sync", headers=headers("staff"))
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["id"]
    got = api.get(f"/sync/jobs/{job_id}", headers=headers("staff")).json()
    assert got["status"] == "done" and got["result"]["added"] == 6
    assert api.get("/sync/jobs/latest", headers=headers("staff")).json()["id"] == job_id

    state = api.get("/sync/status", headers=headers("staff")).json()
    assert state["connected"] and state["cached"] == 6 and state["synced_through"]
    assert state["cached_by_type"]["Expense"] == 1 and state["latest"]["id"] == job_id

    again = api.post("/sync", params={"full": "true"}, headers=headers("staff")).json()
    assert (
        api.get(f"/sync/jobs/{again['id']}", headers=headers()).json()["result"]["mode"] == "full"
    )


def test_sync_needs_a_connection_endpoint(api):
    resp = api.post("/sync", headers=headers())
    assert resp.status_code == 409 and "not connected" in resp.json()["detail"]
    state = api.get("/sync/status", headers=headers()).json()
    assert state == {
        "connected": False,
        "company_name": None,
        "synced_through": None,
        "cached": 0,
        "cached_by_type": {},
        "latest": None,
    }


def test_one_sync_at_a_time_and_never_during_a_reset(api, sessions):
    save(sessions, tokens())
    syncing = running(sessions, "sync")
    resp = api.post("/sync", headers=headers())
    assert resp.status_code == 409 and resp.json()["detail"].startswith("A sync is already")
    resp = api.post("/reset", json={"confirm": "CLEAR"}, headers=headers())
    assert resp.status_code == 409 and resp.json()["detail"].startswith("A sync is already")

    with sessions() as db:  # a sync that stopped reporting is released
        db.get(Job, syncing.id).updated_at = datetime.now(UTC) - timedelta(minutes=30)
        db.commit()
    assert api.post("/sync", headers=headers()).status_code == 202
    with sessions() as db:
        assert "sync stopped" in db.get(Job, syncing.id).message

    running(sessions, "reset")
    resp = api.post("/sync", headers=headers())
    assert resp.status_code == 409 and resp.json()["detail"].startswith("A reset is running")


def test_a_sync_may_run_during_an_upload(api, sessions, http, uploaded):
    running(sessions, "upload")
    assert api.post("/sync", headers=headers()).status_code == 202


def test_an_upload_is_followed_by_a_sync(api, sessions, intuit):
    save(sessions, tokens())
    resp = post_write(api, to_csv(all_types()))
    assert resp.status_code == 202, resp.text
    with sessions() as db:
        job = db.scalars(select(Job).where(Job.kind == "sync")).one()
        assert job.status == "done" and job.result["after_upload"] == resp.json()["id"]
    assert live(sessions) == 6


def test_sync_job_lookups(api, sessions):
    assert api.get(f"/sync/jobs/{uuid4()}", headers=headers()).status_code == 404
    upload = running(sessions, "upload")
    assert api.get(f"/sync/jobs/{upload.id}", headers=headers()).status_code == 404
    assert api.get("/sync/jobs/latest", headers=headers()).json() is None


def test_a_bills_payment_link_is_kept_as_a_bill_payment():
    """A bill's LinkedTxn says how it was paid; the cache keeps BillPayment, the entity
    the payment is read and cached as (found in Phase 5)."""
    bill = {
        "Id": "1",
        "TxnDate": "2026-11-03",
        "LinkedTxn": [
            {"TxnId": "7", "TxnType": "BillPaymentCheck"},
            {"TxnId": "8", "TxnType": "BillPaymentCreditCard"},
            {"TxnId": "9", "TxnType": "PurchaseOrder"},
        ],
    }
    assert sync_module.fields("Bill", bill)["linked"] == [
        {"type": "BillPayment", "id": "7"},
        {"type": "BillPayment", "id": "8"},
        {"type": "PurchaseOrder", "id": "9"},
    ]
