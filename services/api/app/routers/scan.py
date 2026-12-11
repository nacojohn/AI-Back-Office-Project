"""Run full scan (docs/detection.md). Any signed-in user: Staff can run a full scan,
and it only reads from QuickBooks."""

from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Job
from app.db.session import get_db, get_sessions
from app.detection.scan import KIND, new_job, run_scan
from app.qbo import connection
from app.qbo.client import get_http
from app.qbo.sync import KIND as SYNC
from app.security import Caller, get_caller, require_internal_secret
from app.uploads.job import WRITE_KINDS, active_job, busy_message, job_view

router = APIRouter(prefix="/scan", tags=["scan"], dependencies=[Depends(require_internal_secret)])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_scan(
    background: BackgroundTasks,
    caller: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Syncs the cache with QuickBooks, then runs every check, in the background."""
    if connection.load(db) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="QuickBooks is not connected. An Admin connects it."
        )
    # Not on half-written data (an upload), on data being deleted (a reset), or while
    # another sync is writing the cache.
    busy = active_job(db, (KIND, SYNC, *WRITE_KINDS))
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=busy_message(busy))
    job = new_job(db, caller.user_id)
    background.add_task(run_scan, job.id, sessions, settings, http)
    return job_view(job)


@router.get("/jobs/latest")
def latest_scan(_: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict | None:
    """The running scan, else the last one."""
    job = (
        active_job(db, (KIND,))
        or db.scalars(
            select(Job).where(Job.kind == KIND).order_by(Job.created_at.desc()).limit(1)
        ).first()
    )
    return job_view(job) if job else None


@router.get("/jobs/{job_id}")
def get_scan(job_id: UUID, _: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict:
    job = db.get(Job, job_id)
    if job is None or job.kind != KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such scan.")
    return job_view(job)
