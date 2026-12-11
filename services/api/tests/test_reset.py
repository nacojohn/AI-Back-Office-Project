"""The reset job (docs/upload.md, "Reset"), against the fake Intuit. Nothing here
touches a real QuickBooks company."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.db.models import AnomalyLabel, Flag, Job
from app.uploads.reset import ORDER, Resetter, run_reset
from tests.fake_intuit import SETTINGS, TRANSACTIONS, headers, make_client, save, tokens
from tests.test_upload_write import by_note, new_job, post_write, write
from tests.test_uploads import all_types, to_csv


def sample_data(intuit) -> None:
    """Transactions QuickBooks' sandbox comes with, of types the upload never writes."""
    intuit.store["JournalEntry"].append({"Id": "9001", "SyncToken": "3", "TxnDate": "2026-08-01"})
    intuit.store["Estimate"].append({"Id": "9002", "SyncToken": "0", "TxnDate": "2026-09-01"})


def deleted_order(intuit) -> list[str]:
    return [
        next(k for k in item if k not in ("bId", "operation"))
        for b in intuit.api_calls("batch")
        for item in json.loads(b.content)["BatchItemRequest"]
        if item["operation"] == "delete"
    ]


def add_flag_and_label(sessions) -> None:
    with sessions() as db:
        db.add(
            Flag(
                rule_id="duplicate_payment",
                qbo_txn_id="101",
                qbo_txn_type="Bill",
                severity="high",
                status="open",
                trigger="full_scan",
                details={},
                related_txn_ids=[],
            )
        )
        db.add(
            AnomalyLabel(
                txn_id="KL-000101",
                qbo_txn_type="Bill",
                qbo_txn_id="101",
                label="anomaly",
                anomaly_type="duplicate_payment",
                related=[],
            )
        )
        db.commit()


def count(sessions, model) -> int:
    with sessions() as db:
        return db.query(model).count()


# Deleting


def test_every_transaction_is_deleted_payments_first(http, intuit):
    write(http, all_types())
    sample_data(intuit)
    accounts, vendors = len(intuit.store["Account"]), len(intuit.store["Vendor"])
    resetter = Resetter(make_client(http))
    assert resetter.count() == 8

    outcome = resetter.run()
    assert outcome.failed == 0 and outcome.passes == 1
    assert sum(outcome.deleted.values()) == 8
    assert outcome.deleted["Purchase"] == 1 and outcome.deleted["JournalEntry"] == 1
    assert all(intuit.store[e] == [] for e in TRANSACTIONS)
    # Lists stay: the next upload reuses them.
    assert len(intuit.store["Account"]) == accounts and len(intuit.store["Vendor"]) == vendors

    order = deleted_order(intuit)
    assert order.index("BillPayment") < order.index("Bill")
    assert order.index("Payment") < order.index("Invoice")
    assert order.index("Deposit") < order.index("Payment")


def test_every_transaction_type_is_covered():
    assert set(ORDER) == set(TRANSACTIONS)


def test_a_refused_delete_is_tried_again_in_the_next_pass(http, intuit):
    write(http, all_types())
    payment = by_note(intuit, "BillPayment", "KL-000103")
    intuit.refuse_once.add(payment["Id"])  # so its bill is still linked in the first pass

    outcome = Resetter(make_client(http)).run()
    assert outcome.failed == 0 and outcome.passes == 2
    assert all(intuit.store[e] == [] for e in TRANSACTIONS)


def test_what_cant_be_deleted_is_listed_and_the_rest_deleted(http, intuit):
    write(http, all_types())
    payment = by_note(intuit, "BillPayment", "KL-000103")
    intuit.refuse_deletes.add(payment["Id"])  # and its bill stays linked

    outcome = Resetter(make_client(http)).run()
    assert outcome.passes == 2  # the second pass deleted nothing more, so it stopped
    assert outcome.failed == 2
    problems = {f["type"]: f["problem"] for f in outcome.failures}
    assert problems == {"BillPayment": "Books are closed", "Bill": "Transaction is linked"}
    assert sum(outcome.deleted.values()) == 4
    assert all(f["id"] and f["date"] for f in outcome.failures)


def test_a_failed_batch_fails_its_rows_only(http, intuit):
    write(http, all_types())
    intuit.fail_batches = 1  # the first delete batch (deposits)
    outcome = Resetter(make_client(http)).run()
    assert outcome.failed == 0 and outcome.passes == 2  # deposits deleted in pass 2
    assert all(intuit.store[e] == [] for e in TRANSACTIONS)


# The job


def test_job_clears_flags_and_labels_and_records_counts(sessions, http, intuit):
    save(sessions, tokens())
    write(http, all_types())
    add_flag_and_label(sessions)
    job = new_job(sessions, 0)
    run_reset(job.id, sessions, SETTINGS, http)

    with sessions() as db:
        done = db.get(Job, job.id)
        assert done.status == "done", done.message
        assert done.message == "6 transactions deleted."
        assert (done.progress_done, done.progress_total) == (6, 6)
        assert done.result["flags_deleted"] == 1 and done.result["labels_deleted"] == 1
        assert done.result["deleted_by_type"]["Bill"] == 1
    assert count(sessions, Flag) == 0 and count(sessions, AnomalyLabel) == 0


def test_job_reports_what_was_left(sessions, http, intuit):
    save(sessions, tokens())
    write(http, all_types())
    intuit.refuse_deletes.add(by_note(intuit, "Deposit", "KL-000107")["Id"])
    job = new_job(sessions, 0)
    run_reset(job.id, sessions, SETTINGS, http)
    with sessions() as db:
        done = db.get(Job, job.id)
        assert done.status == "done"
        assert done.message == "5 transactions deleted, 1 could not be deleted."
        assert done.result["failures"][0]["type"] == "Deposit"


def test_job_fails_cleanly_when_not_connected_and_keeps_labels(sessions, http):
    add_flag_and_label(sessions)
    job = new_job(sessions, 0)
    run_reset(job.id, sessions, SETTINGS, http)
    with sessions() as db:
        failed = db.get(Job, job.id)
        assert failed.status == "failed" and "not connected" in failed.message
    assert count(sessions, AnomalyLabel) == 1  # nothing is cleared before QuickBooks answers


# Endpoints


def post_reset(api, confirm="CLEAR", access="admin"):
    body = {} if confirm is None else {"confirm": confirm}
    return api.post("/reset", json=body, headers=headers(access))


def running(sessions, kind: str) -> Job:
    with sessions() as db:
        job = Job(kind=kind, status="running", progress_total=1, result={})
        db.add(job)
        db.commit()
        db.refresh(job)
        return job


def test_reset_endpoint_runs_the_job(api, sessions, http, intuit):
    save(sessions, tokens())
    write(http, all_types())
    resp = post_reset(api)
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["id"]
    got = api.get(f"/reset/jobs/{job_id}", headers=headers()).json()
    assert got["status"] == "done" and got["result"]["deleted"] == 6
    assert api.get("/reset/jobs/latest", headers=headers()).json()["id"] == job_id
    assert all(intuit.store[e] == [] for e in TRANSACTIONS)


def test_reset_needs_clear_typed(api, sessions, intuit):
    save(sessions, tokens())
    for confirm in ("clear", "CLEAR ", "", None):
        assert post_reset(api, confirm).status_code == 422
    assert not intuit.api_calls("batch")


def test_reset_needs_a_connection(api):
    resp = post_reset(api)
    assert resp.status_code == 409 and "Connect QuickBooks" in resp.json()["detail"]


def test_reset_and_upload_never_run_together(api, sessions):
    save(sessions, tokens())
    upload = running(sessions, "upload")
    resp = post_reset(api)
    assert resp.status_code == 409 and resp.json()["detail"].startswith("An upload is still")

    with sessions() as db:
        db.get(Job, upload.id).status = "done"
        db.commit()
    reset = running(sessions, "reset")
    resp = post_write(api, to_csv(all_types()))
    assert resp.status_code == 409 and resp.json()["detail"].startswith("A reset is running")

    # A reset that stopped reporting is released.
    with sessions() as db:
        db.get(Job, reset.id).updated_at = datetime.now(UTC) - timedelta(minutes=30)
        db.commit()
    assert post_reset(api).status_code == 202
    with sessions() as db:
        assert "reset stopped" in db.get(Job, reset.id).message


def test_reset_is_admin_only(api, sessions):
    save(sessions, tokens())
    assert post_reset(api, access="staff").status_code == 403
    assert api.get("/reset/jobs/latest", headers=headers("staff")).status_code == 403
    assert api.get(f"/reset/jobs/{uuid4()}", headers=headers("staff")).status_code == 403
    assert api.get(f"/reset/jobs/{uuid4()}", headers=headers()).status_code == 404
    upload = running(sessions, "upload")
    assert api.get(f"/reset/jobs/{upload.id}", headers=headers()).status_code == 404
