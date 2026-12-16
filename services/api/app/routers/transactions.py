"""The Transactions page (docs/upload.md, batch 2f): the cached copy of QuickBooks,
newest first. Any signed-in user. Read from the app's database only, never from
QuickBooks, so browsing costs no QuickBooks calls."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Flag, QboTransaction
from app.db.session import get_db
from app.qbo.sync import TEMPLATE_TYPE
from app.security import Caller, get_caller, require_internal_secret

router = APIRouter(
    prefix="/transactions", tags=["transactions"], dependencies=[Depends(require_internal_secret)]
)

QBO_TYPE = {template: qbo for qbo, template in TEMPLATE_TYPE.items()}
TemplateType = Literal["Bill", "BillPayment", "Expense", "Invoice", "Payment", "Deposit"]
T = QboTransaction


def _open_flag():
    return exists().where(
        Flag.qbo_txn_type == T.qbo_type, Flag.qbo_txn_id == T.qbo_id, Flag.status == "open"
    )


def like_pattern(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("")
def list_transactions(
    type: TemplateType | None = Query(default=None),  # noqa: A002  (the page's word)
    q: str | None = Query(default=None, max_length=100, description="Name, reference or txn_id"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    flagged: bool = Query(default=False, description="Only transactions with an open flag"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
) -> dict:
    where = [T.deleted_at.is_(None)]
    if type:
        where.append(T.qbo_type == QBO_TYPE[type])
    if q and q.strip():
        pattern = like_pattern(q.strip())
        where.append(
            or_(
                T.party_name.ilike(pattern, escape="\\"),
                T.doc_number.ilike(pattern, escape="\\"),
                T.txn_id.ilike(pattern, escape="\\"),
            )
        )
    if date_from:
        where.append(T.txn_date >= date_from)
    if date_to:
        where.append(T.txn_date <= date_to)
    if flagged:
        where.append(_open_flag())

    total = db.scalar(select(func.count()).select_from(T).where(*where))
    rows = db.scalars(
        select(T)
        .where(*where)
        .order_by(T.txn_date.desc().nulls_last(), T.txn_id.desc().nulls_last(), T.qbo_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    refs = _linked_refs(db, rows)
    flags = open_flags_of(db, rows)
    return {
        "items": [_item(r, refs, flags) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def _linked_refs(db: Session, rows: list[T]) -> dict[tuple[str, str], str]:
    """DocNumbers of the bills and invoices that payments on this page pay."""
    wanted = {(link["type"], link["id"]) for r in rows for link in (r.linked or [])}
    if not wanted:
        return {}
    found = db.execute(
        select(T.qbo_type, T.qbo_id, T.doc_number).where(
            or_(*(and_(T.qbo_type == t, T.qbo_id == i) for t, i in wanted))
        )
    ).all()
    return {(t, i): d for t, i, d in found if d}


def open_flags_of(db: Session, rows: list[T]) -> dict[tuple[str, str], list[dict]]:
    keys = {(r.qbo_type, r.qbo_id) for r in rows}
    if not keys:
        return {}
    found = db.scalars(
        select(Flag).where(
            Flag.status == "open",
            or_(*(and_(Flag.qbo_txn_type == t, Flag.qbo_txn_id == i) for t, i in keys)),
        )
    ).all()
    out: dict[tuple[str, str], list[dict]] = {}
    for f in found:
        out.setdefault((f.qbo_txn_type, f.qbo_txn_id), []).append(
            {"id": str(f.id), "rule_id": f.rule_id, "severity": f.severity}
        )
    return out


def _item(r: T, refs: dict, flags: dict) -> dict:
    linked_refs = [
        refs[(link["type"], link["id"])]
        for link in (r.linked or [])
        if (link["type"], link["id"]) in refs
    ]
    return {
        "qbo_type": r.qbo_type,
        "qbo_id": r.qbo_id,
        "type": TEMPLATE_TYPE.get(r.qbo_type, r.qbo_type),
        "txn_id": r.txn_id,
        "date": r.txn_date.isoformat() if r.txn_date else None,
        "party": r.party_name,
        "category": r.category,
        "amount": f"{r.amount:.2f}" if r.amount is not None else None,
        "ref_no": r.doc_number,
        "linked_refs": linked_refs,
        "payment_method": r.payment_method,
        "entered_by": r.entered_by,
        "approved_by": r.approved_by or [],
        "flags": flags.get((r.qbo_type, r.qbo_id), []),
    }
