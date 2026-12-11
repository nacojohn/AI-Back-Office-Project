"""The flags inbox (docs/detection.md, batch 3c). Any signed-in user: Staff view flags
and confirm or dismiss them. Reads only the app's database, never QuickBooks."""

import re
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Flag, Job, QboTransaction, User
from app.db.session import get_db
from app.detection.catalog import CHECKS, SEVERITY_ORDER
from app.detection.scan import KIND as SCAN
from app.qbo.sync import TEMPLATE_TYPE
from app.rag.index import active_index
from app.rag.search import sections_of
from app.security import Caller, get_caller, require_internal_secret
from app.uploads.job import _aware, job_view

router = APIRouter(prefix="/flags", tags=["flags"], dependencies=[Depends(require_internal_secret)])

STATUSES = ("open", "confirmed", "dismissed")
NOTE_MAX = 1000
# "FIN-02, Section 2", "FIN-01, Sections 2 and 5"
CITATION = re.compile(r"([A-Z]+-\d+),\s*Sections?\s+([\d,\sand]+)")

Status = Literal["open", "confirmed", "dismissed"]
Severity = Literal["high", "medium", "low"]


def _iso(value: datetime | None) -> str | None:
    return _aware(value).isoformat() if value else None


def _title(flag: Flag) -> str:
    check = CHECKS.get(flag.rule_id)
    return (flag.details or {}).get("title") or (check.title if check else flag.rule_id)


def summary(flag: Flag) -> dict:
    d = flag.details or {}
    return {
        "id": str(flag.id),
        "rule_id": flag.rule_id,
        "title": _title(flag),
        "severity": flag.severity,
        "status": flag.status,
        "qbo_type": flag.qbo_txn_type,
        "qbo_id": flag.qbo_txn_id,
        "type": TEMPLATE_TYPE.get(flag.qbo_txn_type, flag.qbo_txn_type),
        "txn_id": d.get("txn_id"),
        "date": d.get("date"),
        "party": d.get("party"),
        "amount": d.get("amount"),
        "reason": d.get("reason"),
        "sop": flag.sop_citation,
        "created_at": _iso(flag.created_at),
        "reviewed_at": _iso(flag.reviewed_at),
    }


def _order(flag: Flag) -> tuple:
    """High first, then the newest transaction."""
    day = (flag.details or {}).get("date") or ""
    return (SEVERITY_ORDER.get(flag.severity, 9), _neg(day), str(flag.id))


def _neg(day: str) -> tuple:
    return tuple(-ord(c) for c in day)


def _counts(db: Session) -> dict:
    found = {s: n for s, n in db.execute(select(Flag.status, func.count()).group_by(Flag.status))}
    return {s: found.get(s, 0) for s in STATUSES}


@router.get("")
def list_flags(
    status_: Status = Query(default="open", alias="status"),
    severity: Severity | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
) -> dict:
    """One status's flags, High first, then by transaction date, newest first."""
    query = select(Flag).where(Flag.status == status_)
    if severity:
        query = query.where(Flag.severity == severity)
    flags = sorted(db.scalars(query), key=_order)
    start = (page - 1) * page_size
    return {
        "items": [summary(f) for f in flags[start : start + page_size]],
        "total": len(flags),
        "page": page,
        "page_size": page_size,
        "counts": _counts(db),
    }


def _unpaid(bill: QboTransaction) -> bool:
    return not any(link.get("type") == "BillPayment" for link in bill.linked or [])


@router.get("/summary")
def flags_summary(_: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict:
    """For the Overview and the sidebar."""
    by_severity = {
        s: n
        for s, n in db.execute(
            select(Flag.severity, func.count()).where(Flag.status == "open").group_by(Flag.severity)
        )
    }
    # FIN-10, Section 6: a bill with an open High flag is kept out of the payment run.
    high_bills = db.scalars(
        select(QboTransaction)
        .join(
            Flag,
            (Flag.qbo_txn_type == QboTransaction.qbo_type)
            & (Flag.qbo_txn_id == QboTransaction.qbo_id),
        )
        .where(
            Flag.status == "open",
            Flag.severity == "high",
            QboTransaction.qbo_type == "Bill",
            QboTransaction.deleted_at.is_(None),
        )
    ).unique()
    cached = db.scalar(
        select(func.count()).select_from(QboTransaction).where(QboTransaction.deleted_at.is_(None))
    )
    scan = db.scalars(
        select(Job).where(Job.kind == SCAN).order_by(Job.created_at.desc()).limit(1)
    ).first()
    return {
        "counts": _counts(db),
        "open_by_severity": {s: by_severity.get(s, 0) for s in ("high", "medium", "low")},
        "held_bills": sum(1 for b in high_bills if _unpaid(b)),
        "cached": cached,
        "latest_scan": job_view(scan) if scan else None,
    }


# One flag


def _cached(db: Session, qbo_type: str, qbo_id: str) -> QboTransaction | None:
    return db.get(QboTransaction, (qbo_type, qbo_id))


def _money(value) -> str | None:
    return f"{value:.2f}" if value is not None else None


def _state(db: Session, t: QboTransaction) -> str:
    """Where the record stands: paid or not, what it pays."""
    if t.deleted_at:
        return "Deleted in QuickBooks"
    links = [(link.get("type"), link.get("id")) for link in t.linked or []]
    if t.qbo_type == "Bill":
        pays = [p for kind, i in links if kind == "BillPayment" and (p := _cached(db, kind, i))]
        if pays:
            p = pays[0]
            how = f" by {p.payment_method}" if p.payment_method else ""
            return f"Paid {_day(p.txn_date)}{how}" if p.txn_date else "Paid"
        return f"Unpaid · due {_day(t.due_date)}" if t.due_date else "Unpaid"
    if t.qbo_type == "BillPayment":
        bills = [b for kind, i in links if kind == "Bill" and (b := _cached(db, kind, i))]
        if bills:
            return f"Pays bill {bills[0].doc_number or bills[0].txn_id}"
        return "Pays no bill"
    if t.qbo_type == "Purchase":
        return f"Paid by {t.payment_method}" if t.payment_method else "Paid"
    return ""


def _day(d) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _memo(data: dict) -> str | None:
    for line in data.get("Line") or []:
        if line.get("Description"):
            return line["Description"]
    return None


def record(db: Session, qbo_type: str, qbo_id: str, txn_id: str | None = None) -> dict:
    """A transaction from the cache, for a card beside the flag."""
    t = _cached(db, qbo_type, qbo_id) if qbo_id else None
    base = {"qbo_type": qbo_type, "qbo_id": qbo_id, "type": TEMPLATE_TYPE.get(qbo_type, qbo_type)}
    if t is None:
        return {**base, "found": False, "txn_id": txn_id}
    return {
        **base,
        "found": True,
        "txn_id": t.txn_id,
        "ref_no": t.doc_number,
        "date": t.txn_date.isoformat() if t.txn_date else None,
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "party": t.party_name,
        "category": t.category,
        "amount": _money(t.amount),
        "payment_method": t.payment_method,
        "entered_by": t.entered_by,
        "approved_by": t.approved_by or [],
        "memo": _memo(t.data or {}),
        "state": _state(db, t),
        "deleted": t.deleted_at is not None,
    }


def citations(db: Session, citation: str | None) -> list[dict]:
    """The SOP sections a flag cites, quoted from the active index when it has them."""
    if not citation:
        return []
    index = active_index(db)
    out = []
    for code, numbers in CITATION.findall(citation):
        for number in (int(n) for n in re.findall(r"\d+", numbers)):
            hits = sections_of(db, index, code, number) if index else []
            out.append(
                {
                    "tag": f"{code} §{number}",
                    "title": hits[0].title if hits else None,
                    "section": hits[0].section if hits else None,
                    "text": "\n".join(h.text for h in hits) or None,
                    "link": hits[0].link if hits else None,
                }
            )
    return out


def _load(db: Session, flag_id: UUID) -> Flag:
    flag = db.get(Flag, flag_id)
    if flag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such flag.")
    return flag


def detail(db: Session, flag: Flag) -> dict:
    reviewer = (
        db.execute(select(User.full_name, User.email).where(User.id == flag.reviewed_by)).first()
        if flag.reviewed_by
        else None
    )
    others = db.scalars(
        select(Flag).where(
            Flag.qbo_txn_type == flag.qbo_txn_type,
            Flag.qbo_txn_id == flag.qbo_txn_id,
            Flag.id != flag.id,
        )
    ).all()
    check = CHECKS.get(flag.rule_id)
    return {
        **summary(flag),
        "method": check.method if check else None,
        "trigger": flag.trigger,
        "details": flag.details or {},
        "record": record(db, flag.qbo_txn_type, flag.qbo_txn_id),
        "related": [
            record(db, r.get("type"), r.get("id"), r.get("txn_id"))
            for r in flag.related_txn_ids or []
        ],
        "citations": citations(db, flag.sop_citation),
        "other_flags": [
            {"id": str(o.id), "title": _title(o), "severity": o.severity, "status": o.status}
            for o in sorted(others, key=lambda o: SEVERITY_ORDER.get(o.severity, 9))
        ],
        "review_note": flag.review_note,
        "reviewed_by": (reviewer.full_name or reviewer.email) if reviewer else None,
    }


@router.get("/{flag_id}")
def get_flag(flag_id: UUID, _: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict:
    return detail(db, _load(db, flag_id))


class Review(BaseModel):
    action: Literal["confirm", "dismiss", "reopen"]
    note: str = Field(default="", max_length=NOTE_MAX)


@router.post("/{flag_id}/review")
def review_flag(
    flag_id: UUID,
    body: Review,
    caller: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
) -> dict:
    """Confirm (a real problem; note optional), dismiss (allowed; a reason is required,
    FIN-10, Section 5), or reopen (back to open, the review cleared). Only an Admin
    dismisses a High flag: the app has no Controller role, so Admin stands in for it."""
    flag = _load(db, flag_id)
    note = body.note.strip()
    if body.action == "reopen":
        flag.status, flag.review_note, flag.reviewed_by, flag.reviewed_at = "open", None, None, None
    else:
        if body.action == "dismiss" and flag.severity == "high" and not caller.is_admin:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail="Only an Admin can dismiss a High flag: FIN-10, Section 5 leaves it to "
                "the Controller. Confirm it, or ask an Admin.",
            )
        if body.action == "dismiss" and not note:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Give a reason for dismissing the flag (FIN-10, Section 5).",
            )
        flag.status = "confirmed" if body.action == "confirm" else "dismissed"
        flag.review_note = note or None
        flag.reviewed_by = caller.user_id
        flag.reviewed_at = datetime.now(UTC)
    db.commit()
    return detail(db, flag)
