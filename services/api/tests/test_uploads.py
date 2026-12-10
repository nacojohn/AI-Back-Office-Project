"""Upload checks and preview (docs/upload.md, batch 2a)."""

import csv
import io
import os
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.config import Settings, get_settings
from app.main import app
from app.uploads.checks import check
from app.uploads.parse import FileProblem, read_rows
from app.uploads.template import COLUMNS, MAX_BYTES

REPO = Path(__file__).resolve().parents[3]
GENERATED = Path(os.environ.get("GENERATED_DIR", REPO / "tools" / "generator" / "output"))

BASE = {
    "Bill": {
        "txn_id": "KL-000101",
        "date": "2026-11-03",
        "type": "Bill",
        "vendor_or_customer": "Midwest Paper Products",
        "category": "Inventory Purchases",
        "amount": "4250.00",
        "ref_no": "MPP-88412",
        "due_date": "2026-12-03",
        "memo": "Paper towels",
        "entered_by": "Luis Ortega",
        "approved_by": "Adaeze Okafor",
    },
    "BillPayment": {
        "txn_id": "KL-000103",
        "date": "2026-12-03",
        "type": "BillPayment",
        "vendor_or_customer": "Midwest Paper Products",
        "amount": "4250.00",
        "linked_ref": "MPP-88412",
        "payment_method": "ACH",
        "entered_by": "Priya Raman",
        "approved_by": "Adaeze Okafor",
    },
    "Expense": {
        "txn_id": "KL-000104",
        "date": "2026-11-04",
        "type": "Expense",
        "vendor_or_customer": "Tri-County Fleet Parts",
        "category": "Vehicle Fuel and Maintenance",
        "amount": "312.40",
        "payment_method": "Card",
        "entered_by": "Priya Raman",
        "approved_by": "Marcus Bello",
    },
    "Invoice": {
        "txn_id": "KL-000105",
        "date": "2026-11-04",
        "type": "Invoice",
        "vendor_or_customer": "Riverside Unified Schools",
        "amount": "6840.00",
        "ref_no": "INV-10457",
        "due_date": "2026-12-04",
        "entered_by": "Priya Raman",
    },
    "Payment": {
        "txn_id": "KL-000106",
        "date": "2026-12-01",
        "type": "Payment",
        "vendor_or_customer": "Riverside Unified Schools",
        "amount": "6840.00",
        "linked_ref": "INV-10457",
        "payment_method": "ACH",
        "entered_by": "Priya Raman",
    },
    "Deposit": {
        "txn_id": "KL-000107",
        "date": "2026-12-04",
        "type": "Deposit",
        "vendor_or_customer": "Walk-in Counter Sales",
        "amount": "1210.55",
        "entered_by": "Priya Raman",
    },
}


def row(kind: str, **changes) -> dict:
    return {**BASE[kind], **changes}


def all_types() -> list[dict]:
    return [row(k) for k in BASE]


def to_csv(rows: list[dict], header=COLUMNS) -> bytes:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(header), lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode()


def run(rows: list[dict]):
    return check(read_rows(to_csv(rows), "t.csv"))


def problems(report, column=None) -> list[str]:
    return [p.problem for p in report.errors if column is None or p.column == column]


# --------------------------------------------------------------------- valid data


def test_one_row_of_each_type_passes():
    report = run(all_types())
    assert report.errors == [] and report.warnings == []
    assert len(report.valid) == 6 and report.repeat_rows == 0
    bill = report.valid[0]
    assert bill.amount == bill.amount.quantize(bill.amount) and str(bill.amount) == "4250.00"
    assert bill.due_date.isoformat() == "2026-12-03"


def test_two_approvers_and_optional_payment_method():
    report = run(
        [
            row("Bill", amount="12500.00", approved_by="Adaeze Okafor; Daniel Whitaker"),
            row("Payment", txn_id="KL-9", payment_method=""),
            row("Invoice"),
        ]
    )
    assert report.errors == []
    assert report.valid[0].approved_by == ("Adaeze Okafor", "Daniel Whitaker")


def test_xlsx_with_typed_cells():
    wb = Workbook()
    ws = wb.active
    ws.title = "Template"
    ws.append(list(COLUMNS))
    values = row("Bill", amount=4250.0, ref_no=88412)
    values["date"] = datetime(2026, 11, 3)  # typed as a date in Excel
    ws.append([values.get(c) for c in COLUMNS])
    ws.append([None] * len(COLUMNS))  # blank rows are ignored
    buf = io.BytesIO()
    wb.save(buf)
    report = check(read_rows(buf.getvalue(), "Upload.XLSX"))
    assert report.errors == []
    t = report.valid[0]
    assert (t.date.isoformat(), str(t.amount), t.ref_no, t.row) == (
        "2026-11-03",
        "4250.00",
        "88412",
        2,
    )


# --------------------------------------------------------------------- row errors


@pytest.mark.parametrize(
    ("changes", "column", "fragment"),
    [
        ({"txn_id": ""}, "txn_id", "missing"),
        ({"txn_id": "KL 01"}, "txn_id", "letters, numbers and dashes"),
        ({"date": ""}, "date", "missing"),
        ({"date": "11/03/2026"}, "date", "right form"),
        ({"date": "2026-02-30"}, "date", "real date"),
        ({"type": "Bil"}, "type", '"Bil" is not a type'),
        ({"vendor_or_customer": " "}, "vendor_or_customer", "missing"),
        ({"category": ""}, "category", "required for Bill"),
        ({"category": "Snacks"}, "category", "FIN-04"),
        ({"amount": ""}, "amount", "missing"),
        ({"amount": "$4,250.00"}, "amount", "no $ sign"),
        ({"amount": "4250.005"}, "amount", "2 decimals"),
        ({"amount": "-5"}, "amount", "2 decimals"),
        ({"amount": "0"}, "amount", "more than 0"),
        ({"ref_no": ""}, "ref_no", "required for Bill"),
        ({"due_date": "2026-11-01"}, "due_date", "before the transaction date"),
        ({"due_date": "soon"}, "due_date", "right form"),
        ({"entered_by": ""}, "entered_by", "missing"),
        ({"entered_by": "J. Okafor"}, "entered_by", "not a name in ONB-02"),
        ({"approved_by": ""}, "approved_by", "required for Bill"),
        ({"approved_by": "Adaeze Okafor; Nobody"}, "approved_by", '"Nobody" is not a name'),
        ({"approved_by": "Adaeze Okafor; Adaeze Okafor"}, "approved_by", "two different"),
        (
            {"approved_by": "Adaeze Okafor; Daniel Whitaker; Marcus Bello"},
            "approved_by",
            "two different",
        ),
    ],
)
def test_bill_errors(changes, column, fragment):
    report = run([row("Bill", **changes)])
    assert report.valid == []
    assert any(fragment in p for p in problems(report, column)), problems(report)


def test_type_specific_requirements():
    report = run(
        [
            row("BillPayment", linked_ref="", payment_method=""),
            row("Expense", payment_method="Venmo"),
            row("Invoice", ref_no=""),
        ]
    )
    assert report.valid == []
    got = {(p.column, p.problem) for p in report.errors}
    assert ("linked_ref", "linked_ref is required for BillPayment.") in got
    assert ("payment_method", "payment_method is required for BillPayment.") in got
    assert any(c == "payment_method" and "Venmo" in p for c, p in got)
    assert ("ref_no", "ref_no is required for Invoice.") in got


def test_repeated_txn_id_is_an_error_on_the_later_row():
    report = run([row("Bill"), row("Expense", txn_id="KL-000101")])
    assert [t.type for t in report.valid] == ["Bill"]
    assert report.errors[0].row == 3 and "row 2" in report.errors[0].problem


def test_error_rows_count_rows_not_problems():
    report = run([row("Bill", date="", amount=""), row("Invoice")])
    assert len(report.errors) == 2 and report.error_rows == 1


# --------------------------------------------------------------------- warnings and repeats


def test_unlinked_payment_is_a_warning_not_an_error():
    report = run([row("BillPayment", linked_ref="MPP-00000"), row("Payment")])
    assert report.errors == [] and len(report.valid) == 2
    assert [(w.column, w.row) for w in report.warnings] == [("linked_ref", 2), ("linked_ref", 3)]
    assert "looked up in QuickBooks" in report.warnings[0].problem


def test_link_must_match_the_same_party():
    report = run([row("Bill"), row("BillPayment", vendor_or_customer="Other Vendor")])
    assert [w.column for w in report.warnings] == ["linked_ref"]


def test_unused_columns_are_ignored_with_a_warning():
    report = run([row("Invoice", category="Rent", approved_by="Adaeze Okafor")])
    assert report.errors == []
    assert {w.column for w in report.warnings} == {"category", "approved_by"}
    assert report.valid[0].category is None and report.valid[0].approved_by == ()


def test_repeats_and_ready_counts():
    bill = row("Bill")
    report = run(
        [
            bill,
            {**bill, "txn_id": "KL-2"},
            {**bill, "txn_id": "KL-3"},
            {**bill, "txn_id": "KL-4", "date": "2026-11-04", "due_date": ""},  # different date
            row("Invoice"),
        ]
    )
    assert len(report.repeats) == 1 and [t.row for t in report.repeats[0]] == [2, 3, 4]
    assert report.repeat_rows == 2
    assert len(report.ready(keep_repeats=False)) == 3
    assert len(report.ready(keep_repeats=True)) == 5
    preview = report.preview()
    assert (preview["ready"], preview["ready_keep_repeats"]) == (3, 5)
    assert preview["repeats"][0]["txn_ids"] == ["KL-000101", "KL-2", "KL-3"]


# --------------------------------------------------------------------- file problems


@pytest.mark.parametrize(
    ("data", "name", "fragment"),
    [
        (b"x", "t.pdf", ".xlsx or .csv"),
        (b"", "t.csv", "empty"),
        (to_csv([]), "t.csv", "no transactions"),
        (to_csv([row("Bill")], header=COLUMNS[:-1]), "t.csv", "missing approved_by"),
        (
            to_csv([row("Bill")], header=("date", "txn_id", *COLUMNS[2:])),
            "t.csv",
            "out of order",
        ),
        ("txn_id,date\n".encode("utf-16"), "t.csv", "UTF-8"),
        (b"not a zip", "t.xlsx", "could not be read"),
    ],
)
def test_file_problems(data, name, fragment):
    with pytest.raises(FileProblem, match=fragment):
        read_rows(data, name)


# --------------------------------------------------------------------- the generator's output


@pytest.mark.parametrize("name", ["transactions.csv", "transactions.xlsx"])
def test_generated_file_passes(name):
    """The generator writes valid template files; only its planted unlinked payments warn."""
    path = GENERATED / name
    if not path.exists():
        pytest.skip(f"run the generator first: {path}")
    report = check(read_rows(path.read_bytes(), name))
    assert report.total > 3_000
    assert report.errors == []
    assert report.repeats == []
    assert {w.column for w in report.warnings} == {"linked_ref"}
    assert len(report.warnings) <= 20


# --------------------------------------------------------------------- endpoint


app.dependency_overrides[get_settings] = lambda: Settings(internal_secret="test-secret")
client = TestClient(app)


def caller(access: str) -> dict:
    return {"X-Internal-Secret": "test-secret", "X-User-Id": str(uuid4()), "X-User-Access": access}


def post(data: bytes, name="upload.csv", access="admin", headers=None):
    return client.post(
        "/uploads/check",
        params={"name": name},
        content=data,
        headers={**caller(access), "content-type": "application/octet-stream", **(headers or {})},
    )


def test_endpoint_returns_preview():
    data = to_csv([*all_types(), row("Bill", txn_id="KL-X", date="")])
    resp = post(data)
    assert resp.status_code == 200
    body = resp.json()
    assert body["file"]["name"] == "upload.csv" and body["file"]["size"] == len(data)
    assert len(body["file"]["sha256"]) == 64
    assert (body["rows"], body["ready"], body["error_rows"]) == (7, 6, 1)
    assert body["errors"] == [
        {
            "row": 8,
            "txn_id": "KL-X",
            "column": "date",
            "problem": "Date is missing. Use YYYY-MM-DD.",
        }
    ]
    assert body["by_type"]["Bill"] == 1 and body["first_date"] == "2026-11-03"


def test_endpoint_is_admin_only():
    assert post(to_csv(all_types()), access="staff").status_code == 403


def test_endpoint_refuses_large_wrong_and_unreadable_files():
    assert post(b"x" * (MAX_BYTES + 1)).status_code == 413
    assert post(b"x", headers={"content-length": str(MAX_BYTES + 1)}).status_code == 413
    assert post(b"x", name="upload.pdf").status_code == 415
    assert post(b"", name="upload.csv").status_code == 400
    resp = post(b"a,b\n1,2\n")
    assert resp.status_code == 422 and "header row" in resp.json()["detail"]
