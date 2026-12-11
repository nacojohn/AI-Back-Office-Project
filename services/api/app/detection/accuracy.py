"""The accuracy report (docs/detection.md, batch 3d): the saved flags scored against the
answer key, by anomaly type, on months 13 to 18; months 1 to 12 tuned the limits.

Reads only the app's database. Every flag counts, whatever its review status: the report
measures what the checks raised, not what reviewers decided.

- **Recall**: planted anomalies of a type with a flag of that type on the labelled row or
  on one of its related rows (generator.md: "A flag on a related row counts as catching
  the anomaly"), over the anomalies of that type.
- **Precision**: flags of a type on a row of an anomaly of that type (the labelled row or
  a related one), over all flags of that type. A flag on an anomaly of another type counts
  against it, and is shown apart from flags on decoys and on normal rows.
- **Decoys left alone**: decoys with no flag of any type on them.

The windows follow the cache: month 1 is the month of its first transaction."""

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AnomalyLabel, Flag, Job, QboTransaction
from app.detection.catalog import CHECKS
from app.detection.scan import KIND as SCAN
from app.uploads.job import _aware

TUNING_MONTHS = 12
LIST_MAX = 50  # rows listed per check (missed anomalies, wrong flags)

Key = tuple[str, str]  # QuickBooks type and Id


def add_months(day: date, months: int) -> date:
    n = day.year * 12 + day.month - 1 + months
    return date(n // 12, n % 12 + 1, 1)


@dataclass
class Label:
    txn_id: str
    label: str  # anomaly | decoy
    anomaly_type: str | None
    key: Key
    day: date
    related: list[Key] = field(default_factory=list)
    note: str | None = None


@dataclass
class Window:
    name: str  # tuning | test
    first: date
    last: date  # inclusive

    def holds(self, day: date) -> bool:
        return self.first <= day <= self.last

    def view(self, start: date) -> dict:
        months = (self.first.year - start.year) * 12 + self.first.month - start.month + 1
        span = (self.last.year - self.first.year) * 12 + self.last.month - self.first.month
        return {
            "name": self.name,
            "first": self.first.isoformat(),
            "last": self.last.isoformat(),
            "months": f"{months} to {months + span}",
        }


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def windows(start: date, end: date) -> list[Window]:
    """Months 1 to 12 and the rest, cut to the cache's last transaction."""
    month_one = date(start.year, start.month, 1)
    test_first = add_months(month_one, TUNING_MONTHS)
    out = [Window("tuning", month_one, min(end, date.fromordinal(test_first.toordinal() - 1)))]
    if end >= test_first:
        out.append(Window("test", test_first, end))
    return out


def report(db: Session) -> dict:
    cached: dict[Key, tuple[str | None, date]] = {
        (t, i): (txn, day)
        for t, i, txn, day in db.execute(
            select(
                QboTransaction.qbo_type,
                QboTransaction.qbo_id,
                QboTransaction.txn_id,
                QboTransaction.txn_date,
            ).where(QboTransaction.deleted_at.is_(None), QboTransaction.txn_date.is_not(None))
        )
    }
    labels_saved = db.scalar(select(func.count()).select_from(AnomalyLabel)) or 0
    flags = db.scalars(select(Flag)).all()
    scan = db.scalars(
        select(Job)
        .where(Job.kind == SCAN, Job.status == "done")
        .order_by(Job.updated_at.desc())
        .limit(1)
    ).first()
    base = {
        "labels": labels_saved,
        "flags": len(flags),
        "last_scan": _aware(scan.updated_at).isoformat() if scan else None,
    }
    if not cached:
        return {**base, "ready": False, "reason": "No transactions are cached. Sync first."}
    if not labels_saved:
        return {**base, "ready": False, "reason": "No answer key saved. Upload it above."}

    labels, not_cached = [], 0
    for row in db.scalars(select(AnomalyLabel)):
        key = (row.qbo_txn_type, row.qbo_txn_id)
        if key not in cached:
            not_cached += 1
            continue
        related = [
            (r["qbo_txn_type"], r["qbo_txn_id"])
            for r in row.related or []
            if r.get("qbo_txn_type") and r.get("qbo_txn_id")
        ]
        labels.append(
            Label(
                row.txn_id,
                row.label,
                row.anomaly_type,
                key,
                cached[key][1],
                related,
                row.notes,
            )
        )

    # Which anomalies each row belongs to (as the labelled row or a related one).
    anomaly_rows: dict[Key, list[Label]] = {}
    decoy_rows: dict[Key, Label] = {}
    for lab in labels:
        if lab.label == "anomaly":
            for key in (lab.key, *lab.related):
                anomaly_rows.setdefault(key, []).append(lab)
        else:
            decoy_rows[lab.key] = lab

    flags_on: dict[Key, set[str]] = {}
    for f in flags:
        flags_on.setdefault((f.qbo_txn_type, f.qbo_txn_id), set()).add(f.rule_id)
    flags_not_cached = sum(1 for key in flags_on if key not in cached)

    days = [day for _, day in cached.values()]
    start, end = min(days), max(days)
    return {
        **base,
        "ready": True,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "labels_not_cached": not_cached,
        "flags_not_cached": flags_not_cached,
        "windows": [
            _score(w, start, labels, flags, cached, anomaly_rows, decoy_rows, flags_on)
            for w in windows(start, end)
        ],
    }


def _score(
    window: Window,
    start: date,
    labels: list[Label],
    flags: list[Flag],
    cached: dict[Key, tuple[str | None, date]],
    anomaly_rows: dict[Key, list[Label]],
    decoy_rows: dict[Key, Label],
    flags_on: dict[Key, set[str]],
) -> dict:
    def txn(key: Key) -> str:
        return cached[key][0] or f"{key[0]} {key[1]}"

    checks = []
    for rule in CHECKS:
        planted = [
            lab
            for lab in labels
            if lab.label == "anomaly" and lab.anomaly_type == rule and window.holds(lab.day)
        ]
        missed = [
            lab
            for lab in planted
            if not any(rule in flags_on.get(key, ()) for key in (lab.key, *lab.related))
        ]
        raised = right = 0
        wrong: list[dict] = []
        for f in flags:
            key = (f.qbo_txn_type, f.qbo_txn_id)
            if f.rule_id != rule or key not in cached or not window.holds(cached[key][1]):
                continue
            raised += 1
            on = anomaly_rows.get(key, [])
            if any(lab.anomaly_type == rule for lab in on):
                right += 1
            elif on:
                wrong.append({"txn_id": txn(key), "on": "anomaly", "type": on[0].anomaly_type})
            elif key in decoy_rows:
                wrong.append({"txn_id": txn(key), "on": "decoy", "note": decoy_rows[key].note})
            else:
                wrong.append({"txn_id": txn(key), "on": "normal"})
        found = len(planted) - len(missed)
        checks.append(
            {
                "rule_id": rule,
                "title": CHECKS[rule].title,
                "method": CHECKS[rule].method,
                "planted": len(planted),
                "found": found,
                "recall": _ratio(found, len(planted)),
                "flags": raised,
                "right": right,
                "on_other_anomaly": sum(1 for w in wrong if w["on"] == "anomaly"),
                "on_decoy": sum(1 for w in wrong if w["on"] == "decoy"),
                "on_normal": sum(1 for w in wrong if w["on"] == "normal"),
                "precision": _ratio(right, raised),
                "missed": [{"txn_id": lab.txn_id, "note": lab.note} for lab in missed][:LIST_MAX],
                "wrong": wrong[:LIST_MAX],
            }
        )

    decoys = [lab for lab in labels if lab.label == "decoy" and window.holds(lab.day)]
    flagged = [
        {"txn_id": lab.txn_id, "note": lab.note, "rules": sorted(flags_on[lab.key])}
        for lab in decoys
        if flags_on.get(lab.key)
    ]
    planted = sum(c["planted"] for c in checks)
    found = sum(c["found"] for c in checks)
    raised = sum(c["flags"] for c in checks)
    right = sum(c["right"] for c in checks)
    return {
        **window.view(start),
        "checks": checks,
        "total": {
            "planted": planted,
            "found": found,
            "recall": _ratio(found, planted),
            "flags": raised,
            "right": right,
            "on_other_anomaly": sum(c["on_other_anomaly"] for c in checks),
            "on_decoy": sum(c["on_decoy"] for c in checks),
            "on_normal": sum(c["on_normal"] for c in checks),
            "precision": _ratio(right, raised),
        },
        "decoys": {
            "total": len(decoys),
            "left_alone": len(decoys) - len(flagged),
            "share": _ratio(len(decoys) - len(flagged), len(decoys)),
            "flagged": flagged[:LIST_MAX],
        },
    }
