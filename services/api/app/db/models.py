"""All database tables. Alembic in this service owns the schema; Next.js only
reads and writes `users` and `sessions`."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 768


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    email: Mapped[str] = mapped_column(String(320), unique=True)  # stored lowercased
    full_name: Mapped[str] = mapped_column(String(120), server_default="")
    password_hash: Mapped[str] = mapped_column(Text)
    access_level: Mapped[str] = mapped_column(String(16), default="staff")  # admin | staff
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    """Login session. `id` is the SHA-256 of the cookie token, never the token itself."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)  # hashed token
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InviteCode(Base):
    """Single-use sign-up code created by an Admin."""

    __tablename__ = "invite_codes"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthAttempt(Base):
    """Sign-in and sign-up attempts, used to rate-limit by email and IP."""

    __tablename__ = "auth_attempts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # sign_in | sign_up
    email: Mapped[str | None] = mapped_column(String(320))
    ip: Mapped[str | None] = mapped_column(String(64))
    succeeded: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Flag(Base):
    """One finding of one check (docs/detection.md). A scan never adds a second flag
    for the same check and transaction, whatever the first one's status."""

    __tablename__ = "flags"
    __table_args__ = (
        UniqueConstraint("rule_id", "qbo_txn_type", "qbo_txn_id", name="uq_flags_rule_txn"),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    rule_id: Mapped[str] = mapped_column(String(64), index=True)
    qbo_txn_id: Mapped[str] = mapped_column(String(64), index=True)
    qbo_txn_type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))  # low | medium | high
    # open | confirmed | dismissed
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    trigger: Mapped[str] = mapped_column(String(16))  # full_scan | event
    # title, reason, txn_id, date, party, amount, and the check's own numbers
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    related_txn_ids: Mapped[list] = mapped_column(JSON, default=list)  # [{"type", "id", "txn_id"}]
    sop_citation: Mapped[str | None] = mapped_column(String(255))
    # Written by the answer model on first opening (docs/sop-links.md, 5a), then cached:
    # the explanation, "What should I do?" ([{"text", "cite"}]), the sections they cite
    # (as Hit.view() gives them), the model, when, and the SOP index they came from.
    explanation: Mapped[str | None] = mapped_column(Text)
    next_steps: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    explained_sources: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    explained_by: Mapped[str | None] = mapped_column(String(64))
    explained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    explained_index: Mapped[UUID | None] = mapped_column(
        ForeignKey("sop_indexes.id", ondelete="SET NULL")
    )
    # The latest follow-up email draft (docs/sop-links.md, 5b): to, to_kind, subject,
    # body, sources, model, reviewer, written_at and index (the SOP index's id).
    follow_up: Mapped[dict | None] = mapped_column(JSON)
    # Why it was dismissed (required) or a note on confirming (optional)
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnomalyLabel(Base):
    """Answer key for planted test anomalies and decoys (docs/upload.md, batch 2d),
    found in QuickBooks by the txn_id in each record's private note. Never written to
    QuickBooks. QuickBooks Ids are unique per entity, so the type is part of the key."""

    __tablename__ = "labels"
    __table_args__ = (UniqueConstraint("qbo_txn_type", "qbo_txn_id", name="uq_labels_qbo_txn"),)

    txn_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # the template's
    qbo_txn_type: Mapped[str] = mapped_column(String(32))  # Bill, Purchase, Invoice...
    qbo_txn_id: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(16))  # anomaly | decoy
    anomaly_type: Mapped[str | None] = mapped_column(String(64))  # empty for decoys
    # Other rows involved: [{"txn_id", "qbo_txn_type", "qbo_txn_id"}]; QuickBooks
    # fields are null when the row was not found. A flag on one counts as a catch.
    related: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SopIndex(Base):
    """One build of the SOP index (docs/assistant.md, "Index"). Only one row is active;
    a resync builds a new one and swaps it in when complete."""

    __tablename__ = "sop_indexes"
    __table_args__ = (
        Index(
            "uq_sop_indexes_one_active",
            "status",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    encoder: Mapped[str] = mapped_column(String(64))  # e.g. gemini-embedding-001
    # building | active | retired | failed
    status: Mapped[str] = mapped_column(String(16), default="building")
    # Every file read: [{"id", "title", "code", "mime_type", "modified_time",
    # "checksum", "link", "chunks"}], so the next resync can tell what changed.
    documents: Mapped[list] = mapped_column(JSON, default=list)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SopChunk(Base):
    """One section of an SOP (or part of a long one) with its vector."""

    __tablename__ = "sop_chunks"

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    index_id: Mapped[UUID] = mapped_column(
        ForeignKey("sop_indexes.id", ondelete="CASCADE"), index=True
    )
    doc_id: Mapped[str] = mapped_column(String(128))  # Drive file id
    doc_title: Mapped[str] = mapped_column(String(255))
    sop_code: Mapped[str | None] = mapped_column(String(16))  # FIN-01, from the title
    doc_link: Mapped[str | None] = mapped_column(String(512))  # Drive link
    section: Mapped[str | None] = mapped_column(String(255))  # "Section 3: No splitting"
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


class AppSetting(Base):
    """Settings the Admin changes in the app, such as the SOP encoder (batch 4e)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Onboarding(Base):
    """One person's onboarding checklist (docs/assistant.md, "Onboarding (4d)"): their
    answer to "What will you be working on?", the day-1 and week-1 items built from
    the SOPs, and which items they have ticked. A new answer replaces the row."""

    __tablename__ = "onboarding"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    answer: Mapped[str] = mapped_column(Text)
    intro: Mapped[str] = mapped_column(Text, server_default="")
    items: Mapped[list] = mapped_column(JSON, default=list)  # [{"id", "when", "text", "cite"}]
    sources: Mapped[list] = mapped_column(JSON, default=list)  # the cited sections, with links
    checked: Mapped[list] = mapped_column(JSON, default=list)  # item ids
    model: Mapped[str | None] = mapped_column(String(64))  # the model that wrote it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AiUsage(Base):
    """Requests to AI providers per day, to watch the free tier's daily limits."""

    __tablename__ = "ai_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)  # UTC
    provider: Mapped[str] = mapped_column(String(16), primary_key=True)  # gemini | openai
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)  # embed | generate
    requests: Mapped[int] = mapped_column(Integer, default=0)


class QboConnection(Base):
    """The one QuickBooks company the app is connected to (docs/upload.md, batch 2b).
    Tokens are Fernet-encrypted with QBO_TOKEN_KEY. The refresh token rotates, so the
    newest one is always saved."""

    __tablename__ = "qbo_connection"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)  # always 1
    realm_id: Mapped[str] = mapped_column(String(32))
    company_name: Mapped[str] = mapped_column(String(255), server_default="")
    environment: Mapped[str] = mapped_column(String(16))  # sandbox | production
    access_token: Mapped[str] = mapped_column(Text)  # encrypted
    access_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_token: Mapped[str] = mapped_column(Text)  # encrypted
    refresh_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    connected_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # The cached copy (qbo_transactions) holds every change up to this time. Null
    # means the next sync is a full load (docs/upload.md, batch 2f).
    synced_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QboTransaction(Base):
    """The cached copy of one QuickBooks transaction (docs/upload.md, batch 2f), read
    with change data capture. QuickBooks stays the source of truth: this is only
    written by the sync, and a record deleted in QuickBooks is marked, not removed,
    so a flag pointing at it can still say what it was."""

    __tablename__ = "qbo_transactions"

    qbo_type: Mapped[str] = mapped_column(String(32), primary_key=True)  # Bill, Purchase...
    qbo_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # unique per type only
    txn_id: Mapped[str | None] = mapped_column(String(64), index=True)  # from the private note
    txn_date: Mapped[date | None] = mapped_column(Date, index=True)
    due_date: Mapped[date | None] = mapped_column(Date)
    doc_number: Mapped[str | None] = mapped_column(String(64))
    party_type: Mapped[str | None] = mapped_column(String(16))  # Vendor | Customer
    party_id: Mapped[str | None] = mapped_column(String(64))
    party_name: Mapped[str | None] = mapped_column(String(255))
    category: Mapped[str | None] = mapped_column(String(255))  # expense account name
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    payment_method: Mapped[str | None] = mapped_column(String(32))
    entered_by: Mapped[str | None] = mapped_column(String(120))
    approved_by: Mapped[list] = mapped_column(JSON, default=list)  # names, in order
    linked: Mapped[list] = mapped_column(JSON, default=list)  # [{"type", "id"}]
    sync_token: Mapped[str | None] = mapped_column(String(32))
    qbo_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    qbo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # the whole QuickBooks object
    cached_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Job(Base):
    """Progress for long-running Cloud Run jobs (upload, reset, full scan, resync)."""

    __tablename__ = "jobs"

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|running|done|failed
    progress_done: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    started_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
