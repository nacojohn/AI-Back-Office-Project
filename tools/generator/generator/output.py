"""Writes the transactions (xlsx and csv) and the answer key (csv)."""

import csv
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

from .config import ANSWER_KEY_COLUMNS, COLUMNS, COMPANY
from .model import Txn

FIXED_TIME = datetime(2026, 12, 10)  # keeps workbook properties the same on every run


def row(t: Txn) -> list[str]:
    return [
        t.txn_id,
        t.date.isoformat(),
        t.type,
        t.party,
        t.category or "",
        f"{t.amount / 100:.2f}",
        t.ref_no or "",
        t.linked_ref or "",
        t.method or "",
        t.due.isoformat() if t.due else "",
        t.memo,
        t.entered_by,
        "; ".join(t.approved_by),
    ]


def key_row(t: Txn) -> list[str]:
    related = ";".join(sorted(r.txn_id for r in t.related))
    return [t.txn_id, t.label, t.anomaly_type or "", related, t.note]


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def write_xlsx(path: Path, rows: list[list[str]]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Template"
    ws.append(COLUMNS)
    amount_col = COLUMNS.index("amount")
    for r in rows:
        values: list[str | float | None] = [v or None for v in r]
        values[amount_col] = float(r[amount_col])
        ws.append(values)
    for cell in ws["F"][1:]:
        cell.number_format = "0.00"
    ws.freeze_panes = "A2"
    wb.properties.creator = f"{COMPANY} test-data generator"
    wb.properties.created = wb.properties.modified = FIXED_TIME
    wb.save(path)


def write_all(txns: list[Txn], out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [row(t) for t in txns]
    labelled = [t for t in txns if t.label]
    paths = {
        "xlsx": out_dir / "transactions.xlsx",
        "csv": out_dir / "transactions.csv",
        "key": out_dir / "answer_key.csv",
    }
    write_xlsx(paths["xlsx"], rows)
    write_csv(paths["csv"], COLUMNS, rows)
    write_csv(paths["key"], ANSWER_KEY_COLUMNS, [key_row(t) for t in labelled])
    return paths
