"""The answer key upload (docs/upload.md, batch 2d).

The generator's answer_key.csv names planted anomalies and decoys by template txn_id.
Each one is found in QuickBooks through the `TXN_ID:` in its private note and saved in
`labels` with its QuickBooks type and Id. The key is never written to QuickBooks, and
each upload replaces the labels saved before."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import AnomalyLabel
from app.qbo.client import QboClient
from app.uploads.checks import Problem, _problem, _text
from app.uploads.parse import RawRow
from app.uploads.template import TXN_ID
from app.uploads.write import ENTITY, NOTE_TXN_ID

KEY_COLUMNS = ("txn_id", "label", "anomaly_type", "related_txn_ids", "note")
LAYOUT = "the answer key (txn_id, label, anomaly_type, related_txn_ids, note)"
LABELS = ("anomaly", "decoy")
# The planted anomaly types: tools/generator/generator/config.py and docs/generator.md.
ANOMALY_TYPES = (
    "duplicate_payment",
    "split_under_limit",
    "missing_approval",
    "same_person",
    "new_vendor_large",
    "amount_spike",
    "unusual_combination",
    "weekend_payment",
    "round_amount",
    "payment_no_bill",
    "budget_overrun",
)
LIST_LIMIT = 50  # problems and missing rows listed; counts are always complete


@dataclass(frozen=True)
class KeyRow:
    row: int
    txn_id: str
    label: str
    anomaly_type: str | None
    related: tuple[str, ...]
    note: str | None


@dataclass
class KeyCheck:
    rows: list[KeyRow] = field(default_factory=list)
    errors: list[Problem] = field(default_factory=list)

    def refusal(self) -> dict:
        return {
            "message": "The answer key has errors. Fix them and upload it again; "
            "nothing was saved.",
            "errors": [_problem(p) for p in self.errors[:LIST_LIMIT]],
            "errors_total": len(self.errors),
        }


def check_key(raw_rows: list[RawRow]) -> KeyCheck:
    """Every row must pass: a partial answer key would skew the accuracy report."""
    out = KeyCheck()
    seen: dict[str, int] = {}
    for number, raw in raw_rows:
        txn_id = _text(raw["txn_id"])
        label = _text(raw["label"]).lower()
        kind = _text(raw["anomaly_type"]).lower()
        related = tuple(r.strip() for r in _text(raw["related_txn_ids"]).split(";") if r.strip())
        before = len(out.errors)

        def err(column: str, problem: str) -> None:
            out.errors.append(Problem(number, txn_id, column, problem))  # noqa: B023

        if not txn_id:
            err("txn_id", "Required.")
        elif not TXN_ID.fullmatch(txn_id):
            err("txn_id", "Use letters, numbers and dashes only.")
        elif txn_id in seen:
            err("txn_id", f"Already used on row {seen[txn_id]}.")
        else:
            seen[txn_id] = number

        if label not in LABELS:
            err("label", "Must be anomaly or decoy.")
        elif label == "anomaly" and not kind:
            err("anomaly_type", "Required for an anomaly.")
        elif label == "anomaly" and kind not in ANOMALY_TYPES:
            err("anomaly_type", f"Not a planted anomaly type: {kind}.")
        elif label == "decoy" and kind:
            err("anomaly_type", "Leave it empty for a decoy.")

        bad = [r for r in related if not TXN_ID.fullmatch(r)]
        if bad:
            err("related_txn_ids", "Separate txn_ids with semicolons: " + ", ".join(bad) + ".")
        elif txn_id in related:
            err("related_txn_ids", "A row can't be related to itself.")

        if len(out.errors) == before:
            out.rows.append(
                KeyRow(
                    number,
                    txn_id,
                    label,
                    kind or None,
                    tuple(dict.fromkeys(related)),
                    _text(raw["note"]) or None,
                )
            )
    return out


def find_in_quickbooks(client: QboClient) -> dict[str, tuple[str, str]]:
    """txn_id -> (QuickBooks entity, Id), for every record the upload wrote. The key
    has no dates, so every transaction is read (about 5 pages of 1,000 per type)."""
    found: dict[str, tuple[str, str]] = {}
    for entity in dict.fromkeys(ENTITY.values()):
        for obj in client.query_all(entity):
            match = NOTE_TXN_ID.search(obj.get("PrivateNote") or "")
            if match:
                found.setdefault(match.group(1), (entity, str(obj["Id"])))
    return found


def save_labels(db: Session, rows: list[KeyRow], found: dict[str, tuple[str, str]]) -> dict:
    """Replaces the saved labels with the rows found in QuickBooks. Rows not found are
    listed, not saved: upload the transactions, then the key again."""
    db.execute(delete(AnomalyLabel))
    missing = [r for r in rows if r.txn_id not in found]
    saved = [r for r in rows if r.txn_id in found]
    related_missing = 0
    for r in saved:
        entity, qbo_id = found[r.txn_id]
        related = []
        for other in r.related:
            where = found.get(other)
            related_missing += where is None
            related.append(
                {
                    "txn_id": other,
                    "qbo_txn_type": where[0] if where else None,
                    "qbo_txn_id": where[1] if where else None,
                }
            )
        db.add(
            AnomalyLabel(
                txn_id=r.txn_id,
                qbo_txn_type=entity,
                qbo_txn_id=qbo_id,
                label=r.label,
                anomaly_type=r.anomaly_type,
                related=related,
                notes=r.note,
                created_at=datetime.now(UTC),
            )
        )
    db.flush()
    return {
        "rows": len(rows),
        "saved": len(saved),
        "anomalies": sum(r.label == "anomaly" for r in saved),
        "decoys": sum(r.label == "decoy" for r in saved),
        "not_found": [{"row": r.row, "txn_id": r.txn_id} for r in missing[:LIST_LIMIT]],
        "not_found_total": len(missing),
        "related_not_found_total": related_missing,
    }


def summary(db: Session) -> dict:
    """What the saved answer key holds."""
    rows = db.execute(
        select(AnomalyLabel.label, AnomalyLabel.anomaly_type, func.count()).group_by(
            AnomalyLabel.label, AnomalyLabel.anomaly_type
        )
    ).all()
    by_type: Counter = Counter()
    labels: Counter = Counter()
    for label, kind, n in rows:
        labels[label] += n
        if kind:
            by_type[kind] += n
    saved_at = db.scalar(select(func.max(AnomalyLabel.created_at)))
    if saved_at is not None and saved_at.tzinfo is None:
        saved_at = saved_at.replace(tzinfo=UTC)
    return {
        "total": sum(labels.values()),
        "anomalies": labels["anomaly"],
        "decoys": labels["decoy"],
        "by_type": dict(sorted(by_type.items())),
        "saved_at": saved_at.isoformat() if saved_at else None,
    }
