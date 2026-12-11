"""All database tables. Alembic in this service owns the schema; Next.js only
reads and writes `users` and `sessions`."""

from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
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
    __tablename__ = "flags"
    __table_args__ = (UniqueConstraint("rule_id", "qbo_txn_id", name="uq_flags_rule_txn"),)

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    rule_id: Mapped[str] = mapped_column(String(64), index=True)
    qbo_txn_id: Mapped[str] = mapped_column(String(64), index=True)
    qbo_txn_type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))  # low | medium | high
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | confirmed | dismissed
    trigger: Mapped[str] = mapped_column(String(16))  # full_scan | event
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    related_txn_ids: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[str | None] = mapped_column(Text)
    sop_citation: Mapped[str | None] = mapped_column(String(255))
    dismiss_reason: Mapped[str | None] = mapped_column(Text)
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
    """One full build of the SOP index. Only one row is active; resync builds a new
    one and swaps it in when complete."""

    __tablename__ = "sop_indexes"

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    encoder: Mapped[str] = mapped_column(String(64))  # e.g. gemini-embedding-001
    status: Mapped[str] = mapped_column(String(16), default="building")  # building|active|retired
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SopChunk(Base):
    __tablename__ = "sop_chunks"

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    index_id: Mapped[UUID] = mapped_column(
        ForeignKey("sop_indexes.id", ondelete="CASCADE"), index=True
    )
    doc_id: Mapped[str] = mapped_column(String(128))  # Drive file id
    doc_title: Mapped[str] = mapped_column(String(255))
    section: Mapped[str | None] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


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
