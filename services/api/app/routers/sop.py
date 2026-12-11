"""The SOP index (docs/assistant.md, "Index (4b)" and "Encoder setting (4e)"). Resync
and the encoder choice are Admin only; the status is open to any signed-in user, since
the assistant panel shows the document count."""

from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Job
from app.db.session import get_db, get_sessions
from app.google_api import get_google_http
from app.llm import encoders, usage, writers
from app.rag.drive import TokenSource, get_drive_token
from app.rag.index import KIND, active_index, run_resync
from app.rag.index import status as index_status
from app.security import Caller, get_caller, require_admin, require_internal_secret
from app.uploads.job import active_job, busy_message, job_view

router = APIRouter(prefix="/sop", tags=["sop"], dependencies=[Depends(require_internal_secret)])


def latest_resync(db: Session) -> Job | None:
    """The running resync, else the last one."""
    return (
        active_job(db, (KIND,))
        or db.scalars(
            select(Job).where(Job.kind == KIND).order_by(Job.created_at.desc()).limit(1)
        ).first()
    )


def refuse_if_busy(db: Session) -> None:
    busy = active_job(db, (KIND,))
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=busy_message(busy))


def queue_resync(db: Session, caller: Caller, full: bool) -> Job:
    job = Job(
        kind=KIND,
        status="queued",
        progress_done=0,
        progress_total=0,
        message="Waiting to start",
        result={"full_asked": full},
        started_by=caller.user_id,
    )
    db.add(job)
    db.commit()
    return job


@router.post("/resync", status_code=status.HTTP_202_ACCEPTED)
def start_resync(
    background: BackgroundTasks,
    full: bool = Query(default=False, description="Read every file, not only changed ones"),
    caller: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_google_http),
    token: TokenSource = Depends(get_drive_token),
) -> dict:
    """Builds a new SOP index in the background and swaps it in when complete."""
    refuse_if_busy(db)
    job = queue_resync(db, caller, full)
    background.add_task(run_resync, job.id, sessions, settings, http, token, full)
    return job_view(job)


class EncoderChoice(BaseModel):
    name: Literal["gemini", "openai"]


@router.put("/encoder")
def set_encoder(
    body: EncoderChoice,
    background: BackgroundTasks,
    caller: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_google_http),
    token: TokenSource = Depends(get_drive_token),
) -> dict:
    """Saves the Admin's encoder and, when the active index was built with another,
    starts the full resync that rebuilds it. Questions keep using the active index
    until the new one is swapped in."""
    option = next(o for o in encoders.options(settings) if o.name == body.name)
    if not option.available:
        key = "OPENAI_API_KEY" if body.name == encoders.OPENAI else "GEMINI_API_KEY"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"{option.label} can't be chosen: {key} is not set on the server.",
        )
    # Refused while a resync runs: it was started with the old encoder.
    refuse_if_busy(db)
    encoders.choose(db, body.name, commit=False)
    index = active_index(db)
    if index is not None and index.encoder == option.model:
        db.commit()
        return {"chosen": body.name, "job": None}
    job = queue_resync(db, caller, False)  # commits the choice and the job together
    background.add_task(run_resync, job.id, sessions, settings, http, token, False)
    return {"chosen": body.name, "job": job_view(job)}


@router.get("/status")
def sop_status(
    caller: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """The active index (encoder, documents, sections, when built); for an Admin also
    the model choices, today's usage and the latest resync, so a reopened page can pick
    up its progress."""
    out = index_status(db, settings)
    if caller.is_admin:
        out["encoders"] = {
            "chosen": encoders.chosen(db),
            "options": [o.view() for o in encoders.options(settings)],
        }
        out["answer_models"] = {
            "chosen": writers.chosen(db),
            "options": [o.view() for o in writers.options(settings)],
        }
        out["usage"] = usage.today(db)
        job = latest_resync(db)
        out["latest"] = job_view(job) if job else None
    return out


@router.get("/resync/jobs/latest")
def latest(_: Caller = Depends(require_admin), db: Session = Depends(get_db)) -> dict | None:
    job = latest_resync(db)
    return job_view(job) if job else None


@router.get("/resync/jobs/{job_id}")
def get_resync(
    job_id: UUID, _: Caller = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    job = db.get(Job, job_id)
    if job is None or job.kind != KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such resync.")
    return job_view(job)
