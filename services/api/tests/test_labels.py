"""The answer key upload (docs/upload.md, batch 2d), against the fake Intuit."""

import csv
import io

from app.db.models import AnomalyLabel, Job
from app.uploads.labels import KEY_COLUMNS, LAYOUT, check_key
from app.uploads.parse import read_rows
from tests.fake_intuit import headers, save, tokens
from tests.test_upload_write import new_job, write
from tests.test_uploads import all_types


def key_csv(rows: list[dict], header=KEY_COLUMNS) -> bytes:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(header), lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode()


def key(txn_id: str, label="anomaly", anomaly_type="duplicate_payment", related="", note=""):
    return {
        "txn_id": txn_id,
        "label": label,
        "anomaly_type": anomaly_type if label == "anomaly" else "",
        "related_txn_ids": related,
        "note": note,
    }


def checked(rows: list[dict]):
    return check_key(read_rows(key_csv(rows), "k.csv", KEY_COLUMNS, LAYOUT, "labels"))


def errors(rows: list[dict]) -> list[tuple[str, str]]:
    return [(p.column, p.problem) for p in checked(rows).errors]


def post_key(api, data: bytes, access="admin", name="answer_key.csv"):
    return api.post("/labels", params={"name": name}, content=data, headers=headers(access))


def saved(sessions) -> dict[str, AnomalyLabel]:
    with sessions() as db:
        return {r.txn_id: r for r in db.query(AnomalyLabel).all()}


# Checks


def test_a_good_key_passes():
    result = checked(
        [
            key("KL-000101", related="KL-000103; KL-000105"),
            key("KL-000104", label="decoy", note="Annual insurance premium, allowed"),
        ]
    )
    assert result.errors == []
    first, second = result.rows
    assert first.related == ("KL-000103", "KL-000105")
    assert second.label == "decoy" and second.anomaly_type is None
    assert second.note == "Annual insurance premium, allowed"


def test_each_rule_is_checked():
    assert errors([key("")]) == [("txn_id", "Required.")]
    assert errors([key("KL 1")]) == [("txn_id", "Use letters, numbers and dashes only.")]
    assert errors([key("KL-1"), key("KL-1")]) == [("txn_id", "Already used on row 2.")]
    assert errors([key("KL-1", label="normal")]) == [("label", "Must be anomaly or decoy.")]
    assert errors([key("KL-1", anomaly_type="")]) == [("anomaly_type", "Required for an anomaly.")]
    assert errors([key("KL-1", anomaly_type="typo")]) == [
        ("anomaly_type", "Not a planted anomaly type: typo.")
    ]
    decoy = {**key("KL-1", label="decoy"), "anomaly_type": "round_amount"}
    assert errors([decoy]) == [("anomaly_type", "Leave it empty for a decoy.")]
    assert errors([key("KL-1", related="KL-2, KL-3")]) == [
        ("related_txn_ids", "Separate txn_ids with semicolons: KL-2, KL-3.")
    ]
    assert errors([key("KL-1", related="KL-1")]) == [
        ("related_txn_ids", "A row can't be related to itself.")
    ]


def test_the_generators_key_passes():
    from pathlib import Path

    path = Path(__file__).parents[3] / "tools" / "generator" / "output" / "answer_key.csv"
    if not path.exists():
        return  # the generator's output is not committed
    result = check_key(read_rows(path.read_bytes(), path.name, KEY_COLUMNS, LAYOUT, "labels"))
    assert result.errors == []
    assert len(result.rows) > 100


# Endpoint


def test_labels_are_found_in_quickbooks_and_saved(api, sessions, http, intuit):
    save(sessions, tokens())
    write(http, all_types())
    rows = [
        key("KL-000103", related="KL-000101"),
        key("KL-000104", label="decoy", note="Allowed"),
        key("KL-000999", related="KL-000101"),  # not uploaded
        key("KL-000105", anomaly_type="round_amount", related="KL-000998"),
    ]
    before = len(intuit.requests)
    resp = post_key(api, key_csv(rows))
    assert resp.status_code == 200, resp.text
    assert {r.method for r in intuit.requests[before:]} == {"GET"}  # QuickBooks is only read
    body = resp.json()
    assert body["rows"] == 4 and body["saved"] == 3
    assert body["anomalies"] == 2 and body["decoys"] == 1
    assert body["not_found"] == [{"row": 4, "txn_id": "KL-000999"}]
    assert body["not_found_total"] == 1 and body["related_not_found_total"] == 1
    assert body["summary"]["total"] == 3
    assert body["summary"]["by_type"] == {"duplicate_payment": 1, "round_amount": 1}

    labels = saved(sessions)
    bill = next(r for r in intuit.store["Bill"])
    payment = next(r for r in intuit.store["BillPayment"])
    assert (labels["KL-000103"].qbo_txn_type, labels["KL-000103"].qbo_txn_id) == (
        "BillPayment",
        payment["Id"],
    )
    assert labels["KL-000103"].related == [
        {"txn_id": "KL-000101", "qbo_txn_type": "Bill", "qbo_txn_id": bill["Id"]}
    ]
    assert labels["KL-000104"].qbo_txn_type == "Purchase"  # an Expense
    assert labels["KL-000104"].notes == "Allowed" and labels["KL-000104"].anomaly_type is None
    assert labels["KL-000105"].related == [
        {"txn_id": "KL-000998", "qbo_txn_type": None, "qbo_txn_id": None}
    ]


def test_a_new_key_replaces_the_old(api, sessions, http):
    save(sessions, tokens())
    write(http, all_types())
    post_key(api, key_csv([key("KL-000101"), key("KL-000103")]))
    resp = post_key(api, key_csv([key("KL-000107", label="decoy")]))
    summary = resp.json()["summary"]
    assert (summary["total"], summary["anomalies"], summary["decoys"]) == (1, 0, 1)
    assert list(saved(sessions)) == ["KL-000107"]
    got = api.get("/labels", headers=headers())
    assert got.status_code == 200 and got.json()["decoys"] == 1


def test_a_key_with_errors_saves_nothing(api, sessions, http):
    save(sessions, tokens())
    write(http, all_types())
    post_key(api, key_csv([key("KL-000101")]))
    resp = post_key(api, key_csv([key("KL-000103"), key("KL-000104", label="maybe")]))
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert "nothing was saved" in detail["message"]
    assert detail["errors_total"] == 1
    assert detail["errors"][0] == {
        "row": 3,
        "txn_id": "KL-000104",
        "column": "label",
        "problem": "Must be anomaly or decoy.",
    }
    assert list(saved(sessions)) == ["KL-000101"]  # the earlier key is kept


def test_file_problems_are_refused(api, sessions):
    save(sessions, tokens())
    resp = post_key(api, b"x", name="key.pdf")
    assert resp.status_code == 415 and "answer key" in resp.json()["detail"]
    resp = post_key(api, key_csv([key("KL-1")], header=("txn_id", "label")))
    assert resp.status_code == 422 and "missing anomaly_type" in resp.json()["detail"]
    resp = post_key(api, key_csv([]))
    assert resp.status_code == 422 and "no labels" in resp.json()["detail"]


def test_needs_a_connection_and_no_running_upload(api, sessions):
    data = key_csv([key("KL-000101")])
    resp = post_key(api, data)
    assert resp.status_code == 409 and "Connect QuickBooks" in resp.json()["detail"]

    save(sessions, tokens())
    job = new_job(sessions, 10)
    with sessions() as db:
        db.get(Job, job.id).status = "running"
        db.commit()
    resp = post_key(api, data)
    assert resp.status_code == 409 and "still running" in resp.json()["detail"]


def test_labels_are_admin_only(api):
    assert post_key(api, key_csv([key("KL-1")]), access="staff").status_code == 403
    assert api.get("/labels", headers=headers("staff")).status_code == 403
    empty = api.get("/labels", headers=headers()).json()
    assert empty == {"total": 0, "anomalies": 0, "decoys": 0, "by_type": {}, "saved_at": None}
