"""Writing checked rows to QuickBooks (docs/upload.md, batch 2c), against the fake Intuit."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.models import Job
from app.db.session import get_db, get_sessions
from app.main import app
from app.qbo.client import get_http
from app.qbo.setup import CARD, UNCATEGORIZED, ensure_company, ensure_parties
from app.uploads.checks import check
from app.uploads.job import run_upload
from app.uploads.parse import read_rows
from app.uploads.write import Writer, parties, private_note
from tests.fake_intuit import SETTINGS, make_client, save, tokens
from tests.test_uploads import all_types, row, to_csv


def ready(rows: list[dict]):
    return check(read_rows(to_csv(rows), "t.csv")).ready(keep_repeats=True)


def write(http, rows: list[dict]):
    client = make_client(http)
    txns = ready(rows)
    vendors, customers = parties(txns)
    company = ensure_company(client)
    refs = ensure_parties(client, vendors, customers)
    return Writer(client, company, refs).run(txns), company, refs


def note_of(txn_id: str):
    return lambda r: (r.get("PrivateNote") or "").startswith(f"TXN_ID: {txn_id} ")


def by_note(intuit, entity: str, txn_id: str) -> dict:
    found = [r for r in intuit.store[entity] if note_of(txn_id)(r)]
    assert len(found) == 1, f"{entity} {txn_id}: {len(found)} found"
    return found[0]


def test_each_type_becomes_its_record(http, intuit):
    outcome, company, refs = write(http, all_types())
    assert outcome.failed == 0, outcome.failures
    assert sum(outcome.written.values()) == 6

    bill = by_note(intuit, "Bill", "KL-000101")
    assert bill["DocNumber"] == "MPP-88412" and bill["DueDate"] == "2026-12-03"
    assert bill["VendorRef"]["value"] == refs.vendors["Midwest Paper Products"]
    line = bill["Line"][0]
    assert line["Amount"] == 4250.0 and line["Description"] == "Paper towels"
    assert (
        line["AccountBasedExpenseLineDetail"]["AccountRef"]["value"]
        == company.accounts["Inventory Purchases"]
    )
    assert bill["PrivateNote"] == (
        "TXN_ID: KL-000101 | ENTERED_BY: Luis Ortega | APPROVED_BY: Adaeze Okafor"
    )

    payment = by_note(intuit, "BillPayment", "KL-000103")
    assert payment["Line"][0]["LinkedTxn"] == [{"TxnId": bill["Id"], "TxnType": "Bill"}]
    assert payment["PayType"] == "Check"
    assert payment["CheckPayment"]["BankAccountRef"]["value"] == company.bank

    expense = by_note(intuit, "Purchase", "KL-000104")
    assert expense["PaymentType"] == "CreditCard"
    assert expense["AccountRef"]["value"] == company.accounts[CARD]
    assert expense["PaymentMethodRef"]["value"] == company.methods["Card"]
    assert expense["EntityRef"] == {
        "value": refs.vendors["Tri-County Fleet Parts"],
        "type": "Vendor",
    }

    invoice = by_note(intuit, "Invoice", "KL-000105")
    assert invoice["DocNumber"] == "INV-10457"
    detail = invoice["Line"][0]["SalesItemLineDetail"]
    assert detail["ItemRef"]["value"] == company.item
    assert detail["TaxCodeRef"]["value"] == "NON"  # the template's amount is the total

    received = by_note(intuit, "Payment", "KL-000106")
    assert received["TotalAmt"] == 6840.0
    assert received["Line"][0]["LinkedTxn"] == [{"TxnId": invoice["Id"], "TxnType": "Invoice"}]
    assert received["PaymentMethodRef"]["value"] == company.methods["ACH"]

    deposit = by_note(intuit, "Deposit", "KL-000107")
    assert deposit["DepositToAccountRef"]["value"] == company.bank
    assert (
        deposit["Line"][0]["DepositLineDetail"]["Entity"]["value"]
        == (refs.customers["Walk-in Counter Sales"])
    )


def test_payments_are_written_after_what_they_pay(http, intuit):
    write(http, [row("BillPayment"), row("Payment"), row("Bill"), row("Invoice")])
    batches = intuit.api_calls("batch")
    kinds = [
        next(k for k in item if k not in ("bId", "operation"))
        for b in batches
        for item in json.loads(b.content)["BatchItemRequest"]
    ]
    assert kinds[-2:] == ["BillPayment", "Payment"]


def test_rows_already_in_quickbooks_are_skipped(http, intuit):
    write(http, all_types())
    outcome, _, _ = write(http, all_types())
    assert outcome.skipped == 6 and sum(outcome.written.values()) == 0
    assert len(intuit.store["Bill"]) == 1


def test_an_interrupted_upload_writes_only_the_rest(http, intuit):
    write(http, [row("Bill"), row("Invoice")])
    outcome, _, _ = write(http, all_types())
    assert outcome.skipped == 2 and sum(outcome.written.values()) == 4
    # The payment still finds the bill written by the first upload.
    bill = by_note(intuit, "Bill", "KL-000101")
    assert (
        by_note(intuit, "BillPayment", "KL-000103")["Line"][0]["LinkedTxn"][0]["TxnId"]
        == (bill["Id"])
    )


def test_a_payment_finds_an_older_bill_in_quickbooks(http, intuit):
    intuit.store["Vendor"].append({"Id": "77", "DisplayName": "Midwest Paper Products"})
    intuit.store["Bill"].append(
        {"Id": "900", "DocNumber": "MPP-88412", "VendorRef": {"value": "77"}}
    )
    outcome, _, _ = write(http, [row("BillPayment")])
    paid = by_note(intuit, "BillPayment", "KL-000103")
    assert paid["Line"][0]["LinkedTxn"][0]["TxnId"] == "900"
    assert outcome.unlinked_as_purchase == 0


def test_a_bill_payment_with_no_bill_becomes_a_purchase(http, intuit):
    rows = [
        row("Bill", ref_no="MPP-1"),
        row("BillPayment", linked_ref="MPP-404", payment_method="Check"),
        row(
            "BillPayment",
            txn_id="KL-000200",
            vendor_or_customer="Unknown Supplier",
            linked_ref="US-1",
        ),
    ]
    outcome, company, _ = write(http, rows)
    assert outcome.unlinked_as_purchase == 2
    check_ = by_note(intuit, "Purchase", "KL-000103")
    assert check_["PaymentType"] == "Check"
    line = check_["Line"][0]
    assert line["Description"].startswith("Payment for MPP-404")
    account = line["AccountBasedExpenseLineDetail"]["AccountRef"]["value"]
    assert account == company.accounts["Inventory Purchases"]  # the vendor's usual category
    other = by_note(intuit, "Purchase", "KL-000200")["Line"][0]
    assert (
        other["AccountBasedExpenseLineDetail"]["AccountRef"]["value"]
        == (company.accounts[UNCATEGORIZED])
    )
    assert intuit.store["BillPayment"] == []


def test_a_customer_payment_with_no_invoice_is_left_unapplied(http, intuit):
    outcome, _, _ = write(http, [row("Payment", linked_ref="INV-404")])
    assert outcome.unapplied_payments == 1
    assert "Line" not in by_note(intuit, "Payment", "KL-000106")


def test_repeated_bills_are_paid_one_each(http, intuit):
    rows = [
        row("Bill"),
        row("Bill", txn_id="KL-000102"),
        row("BillPayment"),
        row("BillPayment", txn_id="KL-000108"),
    ]
    write(http, rows)
    linked = {p["Line"][0]["LinkedTxn"][0]["TxnId"] for p in intuit.store["BillPayment"]}
    assert linked == {b["Id"] for b in intuit.store["Bill"]} and len(linked) == 2


def test_refused_rows_are_listed_and_the_rest_written(http, intuit):
    intuit.refuse_names = {"INV-10457"}
    outcome, _, _ = write(http, all_types())
    assert outcome.failed == 1
    assert outcome.failures == [
        {
            "row": 5,
            "txn_id": "KL-000105",
            "type": "Invoice",
            "problem": "Duplicate Name Exists Error",
        }
    ]
    assert sum(outcome.written.values()) == 5
    assert outcome.unapplied_payments == 1  # its payment had no invoice to link to


def test_a_failed_batch_fails_its_rows_only(http, intuit, monkeypatch):
    monkeypatch.setattr("app.uploads.write.BATCH_SIZE", 2)
    client = make_client(http)
    txns = ready([row("Bill", txn_id=f"KL-{i:06}", ref_no=f"R-{i}") for i in range(4)])
    company = ensure_company(client)
    refs = ensure_parties(client, *parties(txns))
    intuit.fail_batches = 1
    done: list[int] = []
    outcome = Writer(client, company, refs, progress=done.append).run(txns)
    assert outcome.failed == 2 and sum(outcome.written.values()) == 2
    assert {f["problem"] for f in outcome.failures} == {"Bad batch"}
    assert done[-1] == 4


def test_private_note_without_approvers():
    (deposit,) = ready([row("Deposit")])
    assert private_note(deposit) == "TXN_ID: KL-000107 | ENTERED_BY: Priya Raman"


# The job


def new_job(sessions, total: int) -> Job:
    with sessions() as db:
        job = Job(kind="upload", status="queued", progress_total=total, result={"file": {}})
        db.add(job)
        db.commit()
        db.refresh(job)
        return job


def test_job_records_progress_and_counts(sessions, http, intuit):
    save(sessions, tokens())
    txns = ready(all_types())
    job = new_job(sessions, len(txns))
    run_upload(job.id, txns, sessions, SETTINGS, http)
    with sessions() as db:
        done = db.get(Job, job.id)
        assert done.status == "done", done.message
        assert done.progress_done == 6
        assert done.message == "6 written."
        assert done.result["written_by_type"]["Bill"] == 1
        assert done.result["file"] == {}  # earlier result kept


def test_job_fails_cleanly_when_not_connected(sessions, http):
    job = new_job(sessions, 1)
    run_upload(job.id, ready([row("Bill")]), sessions, SETTINGS, http)
    with sessions() as db:
        failed = db.get(Job, job.id)
        assert failed.status == "failed"
        assert "not connected" in failed.message


# Endpoints


@pytest.fixture
def api(sessions, http):
    def db():
        with sessions() as s:
            yield s

    before = dict(app.dependency_overrides)
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_sessions] = lambda: sessions
    app.dependency_overrides[get_http] = lambda: http
    yield TestClient(app)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(before)


def headers(access: str = "admin") -> dict:
    return {"X-Internal-Secret": "test-secret", "X-User-Id": str(uuid4()), "X-User-Access": access}


def post_write(api, data: bytes, sha: str | None = None, access="admin", **params):
    return api.post(
        "/uploads/write",
        params={"name": "t.csv", "sha256": sha or hashlib.sha256(data).hexdigest(), **params},
        content=data,
        headers=headers(access),
    )


def test_write_endpoint_runs_the_upload(api, sessions, intuit):
    save(sessions, tokens())
    data = to_csv([*all_types(), row("Bill", txn_id="KL-X", date="")])
    resp = post_write(api, data)
    assert resp.status_code == 202, resp.text
    job = resp.json()
    assert job["progress_total"] == 6
    assert job["result"]["error_rows"] == 1
    # TestClient runs background tasks before returning.
    done = api.get(f"/uploads/jobs/{job['id']}", headers=headers()).json()
    assert done["status"] == "done" and done["result"]["written"] == 6
    assert api.get("/uploads/jobs/latest", headers=headers()).json()["id"] == job["id"]
    assert len(intuit.store["Bill"]) == 1


def test_write_drops_repeats_unless_kept(api, sessions):
    save(sessions, tokens())
    data = to_csv([row("Bill"), row("Bill", txn_id="KL-000102")])
    assert post_write(api, data).json()["progress_total"] == 1
    assert post_write(api, data, keep_repeats="true").json()["progress_total"] == 2


def test_write_refuses_a_changed_file(api, sessions):
    save(sessions, tokens())
    resp = post_write(api, to_csv(all_types()), sha="0" * 64)
    assert resp.status_code == 409 and "changed" in resp.json()["detail"]


def test_write_needs_a_connection(api):
    resp = post_write(api, to_csv(all_types()))
    assert resp.status_code == 409 and "Connect QuickBooks" in resp.json()["detail"]


def test_one_upload_at_a_time_unless_the_other_died(api, sessions):
    save(sessions, tokens())
    job = new_job(sessions, 10)
    with sessions() as db:
        db.get(Job, job.id).status = "running"
        db.commit()
    resp = post_write(api, to_csv(all_types()))
    assert resp.status_code == 409 and "still running" in resp.json()["detail"]

    with sessions() as db:
        db.get(Job, job.id).updated_at = datetime.now(UTC) - timedelta(minutes=30)
        db.commit()
    assert post_write(api, to_csv(all_types())).status_code == 202
    with sessions() as db:
        assert db.get(Job, job.id).status == "failed"


def test_write_and_jobs_are_admin_only(api):
    assert post_write(api, to_csv(all_types()), access="staff").status_code == 403
    assert api.get("/uploads/jobs/latest", headers=headers("staff")).status_code == 403
    assert api.get(f"/uploads/jobs/{uuid4()}", headers=headers("staff")).status_code == 403
    assert api.get(f"/uploads/jobs/{uuid4()}", headers=headers()).status_code == 404
