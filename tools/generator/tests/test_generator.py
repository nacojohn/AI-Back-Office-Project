"""Checks the generated files the way the upload and the Phase 3 scorer will read them."""

import csv
import os
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from generator import config as C
from generator import generate
from generator.dates import in_test_window, paydays
from generator.parties import round_vendors, weekend_ok_vendors
from generator.policy import approvers, in_split_band, is_round

TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "Transaction Upload Template.xlsx"
SEED = int(os.environ.get("GENERATOR_SEED", C.DEFAULT_SEED))  # try other seeds locally


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cents(row: dict[str, str]) -> int:
    return int(Decimal(row["amount"]) * 100)


def day(value: str) -> date:
    return date.fromisoformat(value)


def names(value: str) -> tuple[str, ...]:
    return tuple(n.strip() for n in value.split(";") if n.strip())


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    path = tmp_path_factory.mktemp("run")
    _, paths = generate(SEED, path)
    return paths


@pytest.fixture(scope="module")
def rows(out):
    return read_csv(out["csv"])


@pytest.fixture(scope="module")
def key(out):
    return {k["txn_id"]: k for k in read_csv(out["key"])}


@pytest.fixture(scope="module")
def by_id(rows):
    return {r["txn_id"]: r for r in rows}


def anomaly(key, txn_id, kind=None):
    k = key.get(txn_id)
    return bool(k and k["label"] == "anomaly" and (kind is None or k["anomaly_type"] == kind))


def normal(key, txn_id):
    return not anomaly(key, txn_id)


# --------------------------------------------------------------------- format


def test_header_matches_template(out):
    template = load_workbook(TEMPLATE, read_only=True)["Template"]
    expected = [c.value for c in next(template.iter_rows(max_row=1))]
    assert expected == C.COLUMNS
    with out["csv"].open(encoding="utf-8") as f:
        assert next(csv.reader(f)) == expected
    sheet = load_workbook(out["xlsx"], read_only=True)["Template"]
    assert [c.value for c in next(sheet.iter_rows(max_row=1))] == expected


def test_xlsx_matches_csv(out, rows):
    sheet = load_workbook(out["xlsx"], read_only=True)["Template"]
    xlsx_rows = list(sheet.iter_rows(min_row=2, values_only=True))
    assert len(xlsx_rows) == len(rows)
    for got, want in zip(xlsx_rows, rows, strict=True):
        assert got[0] == want["txn_id"]
        assert f"{got[5]:.2f}" == want["amount"]


def test_row_count_and_period(rows):
    assert 3_000 <= len(rows) <= 5_000
    dates = [day(r["date"]) for r in rows]
    assert min(dates) >= C.START and max(dates) <= C.END
    assert len({r["txn_id"] for r in rows}) == len(rows)


def test_required_fields_and_formats(rows):
    for r in rows:
        t = r["type"]
        assert t in C.TYPES
        assert re.fullmatch(r"KL-\d{6}", r["txn_id"])
        day(r["date"])
        assert r["vendor_or_customer"] and r["entered_by"]
        assert re.fullmatch(r"\d+\.\d{2}", r["amount"]) and cents(r) > 0
        if t in ("Bill", "Expense"):
            assert r["category"], r
        if t in ("Bill", "Invoice"):
            assert r["ref_no"] and r["due_date"], r
            assert day(r["due_date"]) > day(r["date"])
        if t in ("BillPayment", "Payment"):
            assert r["linked_ref"], r
        if t in ("Expense", "BillPayment"):
            assert r["payment_method"] in C.METHODS, r
        if r["payment_method"]:
            assert r["payment_method"] in C.METHODS
        if t in C.OUTGOING:
            assert 1 <= len(names(r["approved_by"])) <= 2, r
        else:
            assert r["approved_by"] == "", r


def test_people_are_from_onb02(rows):
    for r in rows:
        assert r["entered_by"] in C.PEOPLE
        assert set(names(r["approved_by"])) <= set(C.PEOPLE)


# --------------------------------------------------------------------- policy


def test_linked_refs_resolve(rows, key):
    bills = {(r["vendor_or_customer"], r["ref_no"]): r for r in rows if r["type"] == "Bill"}
    invoices = {(r["vendor_or_customer"], r["ref_no"]): r for r in rows if r["type"] == "Invoice"}
    for r in rows:
        k = (r["vendor_or_customer"], r["linked_ref"])
        if r["type"] == "Payment":
            assert k in invoices, r
            assert cents(invoices[k]) == cents(r)
            assert day(r["date"]) > day(invoices[k]["date"])
        elif r["type"] == "BillPayment":
            if anomaly(key, r["txn_id"], "payment_no_bill"):
                assert r["linked_ref"] not in {ref for _, ref in bills}
            else:
                assert k in bills, r
                assert cents(bills[k]) == cents(r)
                assert day(r["date"]) > day(bills[k]["date"])


def test_ref_numbers_are_unique(rows):
    for kind in ("Bill", "Invoice"):
        refs = [r["ref_no"] for r in rows if r["type"] == kind]
        assert len(refs) == len(set(refs)), kind


def test_who_enters(rows, key):
    allowed = {
        "Bill": {C.LUIS, C.PRIYA},
        "BillPayment": {C.PRIYA},
        "Invoice": {C.PRIYA},
        "Payment": {C.PRIYA},
        "Deposit": {C.PRIYA},
    }
    for r in rows:
        if not normal(key, r["txn_id"]):
            continue
        if r["type"] == "Expense":
            expected = C.GRACE if r["category"] == "Payroll" else C.PRIYA
            assert r["entered_by"] == expected, r
        else:
            assert r["entered_by"] in allowed[r["type"]], r


def test_who_approves(rows, key, by_id):
    bills = {(r["vendor_or_customer"], r["ref_no"]): r for r in rows if r["type"] == "Bill"}
    for r in rows:
        if r["type"] not in C.OUTGOING or not normal(key, r["txn_id"]):
            continue
        got = names(r["approved_by"])
        assert r["entered_by"] not in got, r
        if r["type"] == "BillPayment":
            bill = bills[(r["vendor_or_customer"], r["linked_ref"])]
            assert got == names(bill["approved_by"]), r
        else:
            assert got == approvers(r["category"], cents(r)), r


def test_no_split_band_except_planted(rows, key, by_id):
    """Every outgoing row between $4,500 and $4,999.99 is a planted split, or the payment of one."""
    split_refs = {
        (by_id[i]["vendor_or_customer"], by_id[i]["ref_no"])
        for i, k in key.items()
        if k["anomaly_type"] == "split_under_limit"
    }
    for r in rows:
        if r["type"] in C.OUTGOING and in_split_band(cents(r)):
            if r["type"] == "BillPayment":
                assert (r["vendor_or_customer"], r["linked_ref"]) in split_refs, r
            else:
                assert anomaly(key, r["txn_id"], "split_under_limit"), r


def test_no_unplanted_duplicates(rows, key):
    seen = defaultdict(list)
    for r in rows:
        if r["type"] in ("Bill", "Expense"):
            seen[(r["vendor_or_customer"], cents(r))].append(r)
    for group in seen.values():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                if abs((day(a["date"]) - day(b["date"])).days) <= 7:
                    assert anomaly(key, b["txn_id"], "duplicate_payment") or anomaly(
                        key, b["txn_id"], "split_under_limit"
                    ), (a, b)


def test_weekend_payments_are_planted(rows, key):
    ok = weekend_ok_vendors()
    for r in rows:
        if r["type"] in C.OUTGOING and day(r["date"]).weekday() >= 5:
            if r["vendor_or_customer"] not in ok:
                assert anomaly(key, r["txn_id"], "weekend_payment"), r


def test_round_amounts_are_planted(rows, key):
    rounders = round_vendors()
    for r in rows:
        if r["type"] in ("Bill", "Expense") and is_round(cents(r)):
            if r["vendor_or_customer"] not in rounders:
                assert anomaly(key, r["txn_id"], "round_amount"), r


def test_budgets(rows, key):
    """Each category stays within its monthly budget, except planted overruns, and the
    planted row is the one that takes the total over."""
    groups = defaultdict(list)
    for r in rows:
        if r["type"] in ("Bill", "Expense") and r["category"] in C.MONTHLY_BUDGETS:
            d = day(r["date"])
            groups[(r["category"], d.year, d.month)].append(r)
    overruns = 0
    for (cat, _, _), group in groups.items():
        budget = C.MONTHLY_BUDGETS[cat]
        group.sort(key=lambda r: (r["date"], r["txn_id"]))
        planted = [r for r in group if anomaly(key, r["txn_id"], "budget_overrun")]
        if not planted:
            assert sum(cents(r) for r in group) <= budget, cat
            continue
        overruns += 1
        running = 0
        for r in group:
            before, running = running, running + cents(r)
            if running > budget:
                assert r is planted[0] and before <= budget, (cat, r)
                break
    assert overruns == 10


def test_yearly_categories(rows):
    insurance = [r for r in rows if r["category"] == "Insurance"]
    assert len(insurance) == 1
    assert insurance[0]["amount"] == "18600.00" and insurance[0]["date"].startswith("2026-03")


def test_payroll_schedule(rows, key):
    payroll = sorted((r for r in rows if r["category"] == "Payroll"), key=lambda r: r["date"])
    assert [day(r["date"]) for r in payroll] == paydays()
    for r in payroll:
        assert r["vendor_or_customer"] == "QuickBooks Payroll" and r["payment_method"] == "ACH"
    for prev, cur in zip(payroll, payroll[1:], strict=False):
        change = abs(cents(cur) / cents(prev) - 1)
        if change > 0.05:
            assert "bonus" in cur["memo"] or "explained" in cur["memo"], cur
    for r in payroll:
        d = day(r["date"])
        if d.month == 12 and d.day <= 15:
            assert "bonus" in r["memo"] and key[r["txn_id"]]["label"] == "decoy"


def test_new_vendors_first_payment(rows, key):
    """Vendors that first appear after the first two months start small unless planted."""
    outgoing = [r for r in rows if r["type"] in ("Bill", "Expense")]
    amounts = sorted(cents(r) for r in outgoing)
    p95 = amounts[int(len(amounts) * 0.95)]
    first = {}
    for r in sorted(outgoing, key=lambda r: (r["date"], r["txn_id"])):
        first.setdefault(r["vendor_or_customer"], r)
    for r in first.values():
        if day(r["date"]) <= date(2025, 8, 31):
            continue
        k = key.get(r["txn_id"])
        if anomaly(key, r["txn_id"], "new_vendor_large"):
            assert cents(r) > p95, r
        elif not (k and k["label"] == "decoy"):
            assert cents(r) < p95, r


def test_spikes_are_three_to_six_times_usual(rows, key):
    usual = defaultdict(list)
    for r in rows:
        if r["type"] == "Bill" and r["txn_id"] not in key:
            usual[r["vendor_or_customer"]].append(cents(r))
    spikes = [r for r in rows if anomaly(key, r["txn_id"], "amount_spike")]
    assert spikes
    for r in spikes:
        history = sorted(usual[r["vendor_or_customer"]])
        median = history[len(history) // 2]
        assert 2.5 <= cents(r) / median <= 7, r


# --------------------------------------------------------------------- answer key


def test_answer_key(rows, key, by_id):
    assert set(key) <= set(by_id)
    for k in key.values():
        assert k["label"] in ("anomaly", "decoy")
        if k["label"] == "anomaly":
            assert k["anomaly_type"] in C.ANOMALY_TYPES
        else:
            assert k["anomaly_type"] == ""
        for related in filter(None, k["related_txn_ids"].split(";")):
            assert related in by_id
        assert k["note"]


def test_anomaly_rate_and_windows(rows, key, by_id):
    planted = [k for k in key.values() if k["label"] == "anomaly"]
    assert 0.02 <= len(planted) / len(rows) <= 0.03
    windows = defaultdict(set)
    for k in planted:
        windows[k["anomaly_type"]].add(in_test_window(day(by_id[k["txn_id"]]["date"])))
    assert set(windows) == set(C.ANOMALY_TYPES)
    for kind, seen in windows.items():
        assert seen == {False, True}, kind
    decoys = [k for k in key.values() if k["label"] == "decoy"]
    assert 30 <= len(decoys) <= 50


def test_mix_of_types(rows):
    counts = Counter(r["type"] for r in rows)
    assert set(counts) == set(C.TYPES)


# --------------------------------------------------------------------- repeatability


def test_same_seed_same_output(out, tmp_path):
    _, again = generate(SEED, tmp_path)
    assert again["csv"].read_bytes() == out["csv"].read_bytes()
    assert again["key"].read_bytes() == out["key"].read_bytes()
    a = load_workbook(out["xlsx"], read_only=True)["Template"]
    b = load_workbook(again["xlsx"], read_only=True)["Template"]
    assert list(a.iter_rows(values_only=True)) == list(b.iter_rows(values_only=True))


def test_other_seed_differs(out, tmp_path):
    _, other = generate(SEED + 1, tmp_path)
    assert other["csv"].read_bytes() != out["csv"].read_bytes()
