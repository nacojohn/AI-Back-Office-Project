"""Reset QuickBooks data (Admin only); see docs/upload.md, "Reset"."""

from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Job
from app.db.session import get_db, get_sessions
from app.detection.scan import KIND as SCAN
from app.qbo import connection
from app.qbo.client import get_http
from app.qbo.sync import KIND as SYNC
from app.security import Caller, require_admin, require_internal_secret
from app.uploads.job import WRITE_KINDS, active_job, busy_message, job_view
from app.uploads.reset import KIND, run_reset

router = APIRouter(prefix="/reset", tags=["reset"], dependencies=[Depends(require_internal_secret)])


class ResetRequest(BaseModel):
    confirm: Literal["CLEAR"]  # typed by the Admin; checked here too, not only in the page


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_reset(
    body: ResetRequest,
    background: BackgroundTasks,
    caller: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Deletes every transaction in QuickBooks, and the app's flags and labels, in
    the background."""
    if connection.load(db) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Connect QuickBooks on the Admin page first."
        )
    # A sync (or a scan, which syncs first) running alongside would put back rows
    # the reset just cleared.
    busy = active_job(db, (*WRITE_KINDS, SYNC, SCAN))
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=busy_message(busy))
    job = Job(
        kind=KIND,
        status="queued",
        progress_done=0,
        progress_total=0,
        message="Waiting to start",
        result={},
        started_by=caller.user_id,
    )
    db.add(job)
    db.commit()
    background.add_task(run_reset, job.id, sessions, settings, http)
    return job_view(job)


@router.get("/jobs/latest")
def latest_reset(_: Caller = Depends(require_admin), db: Session = Depends(get_db)) -> dict | None:
    """The running reset, else the last one; so a reopened page can pick up the progress."""
    job = (
        active_job(db, (KIND,))
        or db.scalars(
            select(Job).where(Job.kind == KIND).order_by(Job.created_at.desc()).limit(1)
        ).first()
    )
    return job_view(job) if job else None


@router.get("/jobs/{job_id}")
def get_reset(
    job_id: UUID, _: Caller = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    job = db.get(Job, job_id)
    if job is None or job.kind != KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such reset.")
    return job_view(job)
