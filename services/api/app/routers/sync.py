"""Sync the cached copy of QuickBooks (docs/upload.md, batch 2f). Any signed-in user:
a sync only reads from QuickBooks, and Staff can run a full scan, which starts with one."""

from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Job, QboTransaction
from app.db.session import get_db, get_sessions
from app.qbo import connection
from app.qbo.client import get_http
from app.qbo.sync import KIND, TEMPLATE_TYPE, blocking_job, new_job, run_sync
from app.security import Caller, get_caller, require_internal_secret
from app.uploads.job import _aware, active_job, busy_message, job_view

router = APIRouter(prefix="/sync", tags=["sync"], dependencies=[Depends(require_internal_secret)])


def latest_sync(db: Session) -> Job | None:
    """The running sync, else the last one."""
    return (
        active_job(db, (KIND,))
        or db.scalars(
            select(Job).where(Job.kind == KIND).order_by(Job.created_at.desc()).limit(1)
        ).first()
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_sync(
    background: BackgroundTasks,
    full: bool = Query(default=False, description="Read every transaction, not only changes"),
    caller: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Brings the cached copy up to date in the background."""
    if connection.load(db) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="QuickBooks is not connected. An Admin connects it."
        )
    busy = blocking_job(db)
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=busy_message(busy))
    job = new_job(db, caller.user_id, {"full_asked": full})
    background.add_task(run_sync, job.id, sessions, settings, http, full)
    return job_view(job)


@router.get("/status")
def sync_status(_: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict:
    """What the cache holds and when it was last brought up to date."""
    row = connection.load(db)
    counts = dict(
        db.execute(
            select(QboTransaction.qbo_type, func.count())
            .where(QboTransaction.deleted_at.is_(None))
            .group_by(QboTransaction.qbo_type)
        ).all()
    )
    job = latest_sync(db)
    return {
        "connected": row is not None,
        "company_name": row.company_name if row else None,
        "synced_through": _aware(row.synced_through).isoformat()
        if row and row.synced_through
        else None,
        "cached": sum(counts.values()),
        "cached_by_type": {TEMPLATE_TYPE.get(k, k): v for k, v in counts.items()},
        "latest": job_view(job) if job else None,
    }


@router.get("/jobs/latest")
def get_latest(_: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict | None:
    job = latest_sync(db)
    return job_view(job) if job else None


@router.get("/jobs/{job_id}")
def get_sync(job_id: UUID, _: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict:
    job = db.get(Job, job_id)
    if job is None or job.kind != KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such sync.")
    return job_view(job)
