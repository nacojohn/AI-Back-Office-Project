"""The SOP index and its resync job (docs/assistant.md, "Index (4b)").

A resync builds a new index as `building` while the active one keeps answering.
Files unchanged since the active index was built are copied inside the database
(no Drive export, no Gemini request); new and changed files are read and embedded;
files gone from the folder are left out. When the build is complete one transaction
retires the old index and activates the new one. A failed build is marked failed and
the old index stays active."""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

import httpx
from sqlalchemy import delete, insert, literal, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import AppSetting, SopChunk, SopIndex
from app.google_api import GoogleApiError
from app.llm import usage
from app.llm.gemini import GeminiEncoder
from app.rag.drive import READABLE, DriveClient, DriveFile, TokenSource
from app.rag.sections import chunk
from app.uploads.job import STOPPED, _aware, job_updater

log = logging.getLogger(__name__)

KIND = "resync"
ENCODER_SETTING = "sop_encoder"
EXPECTED = (GoogleApiError,)


class ResyncError(Exception):
    """A resync that can't go ahead; the message is fit to show an Admin."""


def encoder_name(db: Session, settings: Settings) -> str:
    """The encoder new indexes are built with: the Admin's choice (batch 4e), else
    GEMINI_EMBED_MODEL."""
    row = db.get(AppSetting, ENCODER_SETTING)
    chosen = (row.value or {}).get("name") if row else None
    return chosen or settings.gemini_embed_model


def make_encoder(name: str, settings: Settings, http: httpx.Client, on_request) -> GeminiEncoder:
    if name.startswith("gemini"):
        return GeminiEncoder(http, settings.gemini_api_key, name, on_request)
    raise ResyncError(f"The encoder {name} is not available.")


def active_index(db: Session) -> SopIndex | None:
    return db.scalars(select(SopIndex).where(SopIndex.status == "active")).first()


@dataclass
class Plan:
    unchanged: list[DriveFile] = field(default_factory=list)
    changed: list[DriveFile] = field(default_factory=list)
    new: list[DriveFile] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)  # entries of the old index
    skipped: list[DriveFile] = field(default_factory=list)  # not a readable type
    full_reason: str | None = None  # why everything is read again

    @property
    def to_read(self) -> list[DriveFile]:
        return self.changed + self.new


def same(f: DriveFile, entry: dict) -> bool:
    return (
        f.modified_time == entry.get("modified_time")
        and f.mime_type == entry.get("mime_type")
        and f.checksum == entry.get("checksum")
    )


def plan_resync(
    files: list[DriveFile], previous: SopIndex | None, encoder: str, full: bool
) -> Plan:
    plan = Plan(skipped=[f for f in files if f.mime_type not in READABLE])
    readable = [f for f in files if f.mime_type in READABLE]
    if previous is None:
        plan.full_reason = "no index yet"
    elif previous.encoder != encoder:
        # Vectors from two encoders can't be mixed.
        plan.full_reason = f"the encoder changed to {encoder}"
    elif full:
        plan.full_reason = "full resync asked"
    before = {} if previous is None else {d["id"]: d for d in previous.documents or []}
    for f in readable:
        entry = before.get(f.id)
        if entry is None:
            plan.new.append(f)
        elif plan.full_reason or not same(f, entry):
            plan.changed.append(f)
        else:
            plan.unchanged.append(f)
    present = {f.id for f in readable}
    plan.removed = [d for d in before.values() if d["id"] not in present]
    return plan


def document_entry(f: DriveFile, code: str | None, title: str, chunks: int) -> dict:
    return {
        "id": f.id,
        "name": f.name,
        "title": title,
        "code": code,
        "mime_type": f.mime_type,
        "modified_time": f.modified_time,
        "checksum": f.checksum,
        "link": f.link,
        "chunks": chunks,
    }


def copy_chunks(db: Session, source: UUID, target: UUID, doc_ids: list[str]) -> int:
    """Copies the chunks and vectors of these files from one index into another, in
    one INSERT ... SELECT."""
    if not doc_ids:
        return 0
    columns = ["doc_id", "doc_title", "sop_code", "doc_link", "section", "content", "embedding"]
    rows = select(
        literal(target, SopChunk.__table__.c.index_id.type),
        *(SopChunk.__table__.c[c] for c in columns),
    ).where(SopChunk.index_id == source, SopChunk.doc_id.in_(doc_ids))
    # Without include_defaults=False the Python-side uuid4 default would be bound once
    # and given to every row; the database's gen_random_uuid() makes one per row.
    copy = insert(SopChunk).from_select(["index_id", *columns], rows, include_defaults=False)
    return db.execute(copy).rowcount


def abandon_builds(db: Session) -> None:
    """A build left `building` by a process that died is marked failed and its chunks
    dropped. Only one resync runs at a time, so none is still going."""
    stale = list(db.scalars(select(SopIndex.id).where(SopIndex.status == "building")))
    if stale:
        db.execute(delete(SopChunk).where(SopChunk.index_id.in_(stale)))
        db.execute(
            update(SopIndex)
            .where(SopIndex.id.in_(stale))
            .values(
                status="failed",
                error="The build stopped before it finished.",
                finished_at=datetime.now(UTC),
            )
        )


def swap(db: Session, index_id: UUID) -> None:
    """Retires the active index and activates this one, in the caller's transaction.
    The retire runs first: the database allows only one active index. Chunks of
    indexes no longer active are dropped; their rows stay as history."""
    db.execute(update(SopIndex).where(SopIndex.status == "active").values(status="retired"))
    db.execute(
        update(SopIndex)
        .where(SopIndex.id == index_id)
        .values(status="active", finished_at=datetime.now(UTC))
    )
    old = select(SopIndex.id).where(SopIndex.status.in_(("retired", "failed")))
    db.execute(delete(SopChunk).where(SopChunk.index_id.in_(old)))


def fail_build(sessions: sessionmaker, index_id: UUID, message: str) -> None:
    with sessions() as db:
        db.execute(delete(SopChunk).where(SopChunk.index_id == index_id))
        db.execute(
            update(SopIndex)
            .where(SopIndex.id == index_id)
            .values(status="failed", error=message, finished_at=datetime.now(UTC))
        )
        db.commit()


def summary(plan: Plan, sections: int) -> str:
    if plan.full_reason:
        text = f"Full resync ({plan.full_reason}): {len(plan.to_read)} files read"
        if plan.removed:
            text += f", {len(plan.removed)} removed"
    else:
        text = (
            f"{len(plan.changed)} changed, {len(plan.new)} new, "
            f"{len(plan.unchanged)} unchanged, {len(plan.removed)} removed"
        )
    text += f". {sections:,} sections indexed."
    if plan.skipped:
        n = len(plan.skipped)
        text += f" {n} {'file' if n == 1 else 'files'} skipped: not a Google Doc, PDF or Word file."
    return text


def run_resync(
    job_id: UUID,
    sessions: sessionmaker,
    settings: Settings,
    http: httpx.Client,
    token: TokenSource,
    full: bool = False,
) -> None:
    update_job = job_updater(sessions, job_id)
    index_id: UUID | None = None
    try:
        update_job(status="running", message="Listing the SOPs folder")
        if not settings.sop_folder_id:
            raise ResyncError(
                "SOP_FOLDER_ID is not set: the server doesn't know which folder to read."
            )
        with sessions() as db:
            abandon_builds(db)
            encoder_used = encoder_name(db, settings)
            previous = active_index(db)
            if previous is not None:
                db.expunge(previous)
            index = SopIndex(encoder=encoder_used, status="building", documents=[], chunk_count=0)
            db.add(index)
            db.commit()
            index_id = index.id
        count_usage = usage.recorder(sessions, "gemini", "embed")
        embedding = {"done": 0, "total": 0}

        def embedded(texts: int) -> None:
            # Also keeps the job fresh while the pacer waits for the next minute.
            count_usage(texts)
            embedding["done"] += texts
            update_job(message=f"Embedding sections: {embedding['done']} of {embedding['total']}")

        encoder = make_encoder(encoder_used, settings, http, embedded)

        drive = DriveClient(http, token)
        plan = plan_resync(drive.list_folder(settings.sop_folder_id), previous, encoder_used, full)
        if not plan.unchanged and not plan.to_read:
            raise ResyncError(
                "The SOPs folder has no Google Docs, PDF or Word files, so the index was "
                "kept as it was."
            )

        with sessions() as db:
            copied = (
                copy_chunks(db, previous.id, index_id, [f.id for f in plan.unchanged])
                if previous is not None
                else 0
            )
            db.commit()
        old = {} if previous is None else {d["id"]: d for d in previous.documents or []}
        documents = [{**old[f.id], "name": f.name, "link": f.link} for f in plan.unchanged]

        update_job(
            progress_total=len(plan.to_read),
            message=f"Reading {len(plan.to_read)} files from Drive",
            result={"copied_sections": copied},
        )
        pending = []
        for n, f in enumerate(plan.to_read, start=1):
            code, title, chunks = chunk(drive.read(f), f.title)
            documents.append(document_entry(f, code, title, len(chunks)))
            pending += [(f, c) for c in chunks]
            update_job(progress_done=n)

        embedding["total"] = len(pending)
        if pending:
            # The free tier takes 90 sections a minute, so a full build of the 19 SOPs
            # (about 150 sections) takes about two minutes.
            update_job(message=f"Embedding sections: 0 of {len(pending)}")
        vectors = encoder.embed([c.embed_text for _, c in pending], "RETRIEVAL_DOCUMENT")

        with sessions() as db:
            db.add_all(
                SopChunk(
                    index_id=index_id,
                    doc_id=f.id,
                    doc_title=c.title,
                    sop_code=c.code,
                    doc_link=f.link,
                    section=c.section,
                    content=c.text,
                    embedding=v,
                )
                for (f, c), v in zip(pending, vectors, strict=True)
            )
            documents.sort(key=lambda d: (d.get("code") or "~", d["title"]))
            sections = copied + len(pending)
            db.execute(
                update(SopIndex)
                .where(SopIndex.id == index_id)
                .values(documents=documents, chunk_count=sections)
            )
            swap(db, index_id)
            db.commit()
    except (ResyncError, *EXPECTED) as e:
        if index_id is not None:
            fail_build(sessions, index_id, str(e))
        update_job(status="failed", message=str(e))
        return
    except Exception:
        log.exception("resync job %s failed", job_id)
        if index_id is not None:
            fail_build(sessions, index_id, STOPPED[KIND])
        update_job(status="failed", message=STOPPED[KIND])
        return

    update_job(
        status="done",
        progress_done=len(plan.to_read),
        message=summary(plan, sections),
        result={
            "index_id": str(index_id),
            "encoder": encoder_used,
            "full": plan.full_reason is not None,
            "full_reason": plan.full_reason,
            "changed": [f.name for f in plan.changed],
            "new": [f.name for f in plan.new],
            "unchanged": len(plan.unchanged),
            "removed": [d.get("name") or d["title"] for d in plan.removed],
            "skipped": [f.name for f in plan.skipped],
            "documents": len(documents),
            "sections": sections,
            "embed_requests": encoder.requests,
            "embed_texts": encoder.texts,
        },
    )


def status(db: Session, settings: Settings) -> dict:
    """The active index, for the Admin page's "SOP source" panel and the assistant."""
    index = active_index(db)
    return {
        "encoder": encoder_name(db, settings),
        "active": None
        if index is None
        else {
            "id": str(index.id),
            "encoder": index.encoder,
            "documents": len(index.documents or []),
            "sections": index.chunk_count,
            "built_at": _aware(index.finished_at or index.created_at).isoformat(),
            "files": [
                {k: d.get(k) for k in ("title", "code", "link", "chunks")}
                for d in index.documents or []
            ],
        },
    }
