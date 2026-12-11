"""The upload job: one `jobs` row per confirmed upload, written to as the rows go in.

The file is never stored, so the job runs in the FastAPI process that received it
(a background task), not as a separate Cloud Run job."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Job
from app.qbo.client import QboError
from app.qbo.connection import NotConnected, connected_client
from app.qbo.oauth import NotConfigured, OAuthError
from app.qbo.setup import SetupError, ensure_company, ensure_parties
from app.uploads.checks import Txn
from app.uploads.write import Writer, parties

log = logging.getLogger(__name__)

KIND = "upload"
# A running job that has not reported for this long is taken to have died with its
# process (progress is saved after every batch of 30 rows).
STALE_AFTER = timedelta(minutes=10)
AGAIN = "Upload the file again: rows already in QuickBooks are skipped."
EXPECTED = (NotConnected, NotConfigured, OAuthError, QboError, SetupError)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# Jobs that write to QuickBooks: only one runs at a time.
WRITE_KINDS = ("upload", "reset")
STOPPED = {
    "upload": f"The upload stopped unexpectedly. {AGAIN}",
    "reset": "The reset stopped unexpectedly. Run it again: it deletes what is left.",
    "sync": "The sync stopped unexpectedly. Sync again.",
    "resync": "The SOP resync stopped unexpectedly. Resync again: the old index is still in use.",
    "scan": "The scan stopped unexpectedly. Run it again: flags already saved are kept.",
}
BUSY = {
    "upload": "An upload is still running. Wait for it to finish.",
    "reset": "A reset is running. Wait for it to finish.",
    "sync": "A sync is already running. Wait for it to finish.",
    "resync": "An SOP resync is already running. Wait for it to finish.",
    "scan": "A scan is already running. Wait for it to finish.",
}


def active_job(db: Session, kinds: tuple[str, ...] = WRITE_KINDS) -> Job | None:
    """The job of these kinds still queued or running, if any. A stale one is marked
    failed, so a crash can't block the next job."""
    while True:
        job = db.scalars(
            select(Job)
            .where(Job.kind.in_(kinds), Job.status.in_(("queued", "running")))
            .order_by(Job.created_at.desc())
            .limit(1)
        ).first()
        if job is None or _aware(job.updated_at) >= datetime.now(UTC) - STALE_AFTER:
            return job
        job.status = "failed"
        job.message = STOPPED.get(job.kind, "The job stopped unexpectedly.")
        job.updated_at = datetime.now(UTC)
        db.commit()


def active_upload(db: Session) -> Job | None:
    """The upload still queued or running, if any."""
    return active_job(db, (KIND,))


def busy_message(job: Job) -> str:
    return BUSY.get(job.kind, "Another job is still running. Wait for it to finish.")


def job_updater(sessions: sessionmaker, job_id: UUID) -> Callable[..., None]:
    """Saves a background job's fields, merging `result`, in a short transaction of its
    own, so the page polling the job sees each step."""

    def update(result: dict | None = None, **fields) -> None:
        with sessions() as db:
            job = db.get(Job, job_id)
            for name, value in fields.items():
                setattr(job, name, value)
            if result:
                job.result = {**(job.result or {}), **result}
            job.updated_at = datetime.now(UTC)
            db.commit()

    return update


def job_view(job: Job) -> dict:
    return {
        "id": str(job.id),
        "status": job.status,
        "progress_done": job.progress_done,
        "progress_total": job.progress_total,
        "message": job.message,
        "result": job.result or {},
        "created_at": _aware(job.created_at).isoformat(),
        "updated_at": _aware(job.updated_at).isoformat(),
    }


def run_upload(
    job_id: UUID,
    txns: list[Txn],
    sessions: sessionmaker,
    settings: Settings,
    http: httpx.Client,
) -> None:
    update = job_updater(sessions, job_id)
    try:
        update(status="running", message="Setting up accounts, vendors and customers")
        client = connected_client(sessions, settings, http)
        company = ensure_company(client)
        vendors, customers = parties(txns)
        refs = ensure_parties(client, vendors, customers)
        update(
            message="Writing rows",
            result={"setup_created": len(company.created) + len(refs.created)},
        )
        writer = Writer(client, company, refs, progress=lambda done: update(progress_done=done))
        outcome = writer.run(txns)
    except EXPECTED as e:
        update(status="failed", message=str(e))
        return
    except Exception:
        log.exception("upload job %s failed", job_id)
        update(status="failed", message=f"The upload failed unexpectedly. {AGAIN}")
        return

    result = outcome.as_dict()
    parts = [f"{result['written']:,} written"]
    if outcome.skipped:
        parts.append(f"{outcome.skipped:,} already in QuickBooks")
    if outcome.failed:
        parts.append(f"{outcome.failed:,} failed")
    update(
        status="done",
        progress_done=len(txns),
        message=", ".join(parts) + ".",
        result=result,
    )
