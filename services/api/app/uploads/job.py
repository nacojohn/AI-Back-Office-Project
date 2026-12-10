"""The upload job: one `jobs` row per confirmed upload, written to as the rows go in.

The file is never stored, so the job runs in the FastAPI process that received it
(a background task), not as a separate Cloud Run job."""

import logging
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


def active_upload(db: Session) -> Job | None:
    """The upload still queued or running, if any. A stale one is marked failed."""
    job = db.scalars(
        select(Job)
        .where(Job.kind == KIND, Job.status.in_(("queued", "running")))
        .order_by(Job.created_at.desc())
        .limit(1)
    ).first()
    if job and _aware(job.updated_at) < datetime.now(UTC) - STALE_AFTER:
        job.status = "failed"
        job.message = f"The upload stopped unexpectedly. {AGAIN}"
        job.updated_at = datetime.now(UTC)
        db.commit()
        return None
    return job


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
    def update(result: dict | None = None, **fields) -> None:
        with sessions() as db:
            job = db.get(Job, job_id)
            for name, value in fields.items():
                setattr(job, name, value)
            if result:
                job.result = {**(job.result or {}), **result}
            job.updated_at = datetime.now(UTC)
            db.commit()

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
