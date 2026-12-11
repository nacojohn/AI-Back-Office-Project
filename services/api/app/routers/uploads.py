"""Upload checks and preview (batch 2a) and writing to QuickBooks (batch 2c); see
docs/upload.md. The file is read into memory, checked and discarded: it is never
written to disk or the database."""

import hashlib
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Job
from app.db.session import get_db, get_sessions
from app.qbo import connection
from app.qbo.client import get_http
from app.qbo.sync import sync_after_upload
from app.security import Caller, require_admin, require_internal_secret
from app.uploads.checks import Report, check
from app.uploads.job import KIND, active_job, active_upload, busy_message, job_view, run_upload
from app.uploads.parse import FileProblem, file_type, read_rows
from app.uploads.template import MAX_BYTES

router = APIRouter(
    prefix="/uploads", tags=["uploads"], dependencies=[Depends(require_internal_secret)]
)

TOO_LARGE = f"The file is over {MAX_BYTES // (1024 * 1024)} MB."
NAME = Query(min_length=1, max_length=255, description="The file's name")


async def read_body(request: Request) -> bytes:
    """The raw request body, refused as soon as it passes MAX_BYTES. Read in memory:
    UploadFile would spill files over 1 MB to a temporary file on disk."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE)
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="The file is empty.")
    return bytes(data)


async def checked_file(request: Request, name: str) -> tuple[bytes, Report]:
    try:
        file_type(name)
    except FileProblem as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(e)) from None
    data = await read_body(request)
    try:
        rows = read_rows(data, name)
    except FileProblem as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e)) from None
    return data, check(rows)


def file_info(name: str, data: bytes) -> dict:
    return {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


@router.post("/check")
async def check_upload(
    request: Request,
    name: str = NAME,
    _: Caller = Depends(require_admin),
) -> dict:
    """Checks every row and returns the preview. The body is the file itself."""
    data, report = await checked_file(request, name)
    return {"file": file_info(name, data), **report.preview()}


@router.post("/write", status_code=status.HTTP_202_ACCEPTED)
async def write_upload(
    request: Request,
    background: BackgroundTasks,
    name: str = NAME,
    sha256: str = Query(pattern=r"^[0-9a-f]{64}$", description="The preview's fingerprint"),
    keep_repeats: bool = Query(default=False, description="Keep both of each repeated row"),
    caller: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Checks the file again, records the upload and writes its rows in the background.
    The body is the same file as the preview's."""
    data, report = await checked_file(request, name)
    info = file_info(name, data)
    if info["sha256"] != sha256:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The file changed since it was checked. Check it again.",
        )
    txns = report.ready(keep_repeats)
    if not txns:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="No rows are ready.")
    if connection.load(db) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Connect QuickBooks on the Admin page first."
        )
    busy = active_job(db)
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=busy_message(busy))

    job = Job(
        kind=KIND,
        status="queued",
        progress_done=0,
        progress_total=len(txns),
        message="Waiting to start",
        result={
            "file": info,
            "keep_repeats": keep_repeats,
            "rows": report.total,
            "error_rows": report.error_rows,
            "repeat_rows_dropped": 0 if keep_repeats else report.repeat_rows,
        },
        started_by=caller.user_id,
    )
    db.add(job)
    db.commit()
    background.add_task(run_upload, job.id, txns, sessions, settings, http)
    # Runs after the upload: brings the cached copy up to date for the scan.
    background.add_task(sync_after_upload, job.id, sessions, settings, http)
    return job_view(job)


@router.get("/jobs/latest")
def latest_upload(_: Caller = Depends(require_admin), db: Session = Depends(get_db)) -> dict | None:
    """The running upload, else the last one; so a closed tab can pick up the progress."""
    job = (
        active_upload(db)
        or db.scalars(
            select(Job).where(Job.kind == KIND).order_by(Job.created_at.desc()).limit(1)
        ).first()
    )
    return job_view(job) if job else None


@router.get("/jobs/{job_id}")
def get_upload(
    job_id: UUID, _: Caller = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    job = db.get(Job, job_id)
    if job is None or job.kind != KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such upload.")
    return job_view(job)
