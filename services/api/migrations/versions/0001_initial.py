"""initial schema: users, sessions, flags, labels, SOP index, jobs

Revision ID: 0001
Revises:
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = sa.Uuid()
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("access_level", sa.String(16), nullable=False, server_default="staff"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("access_level IN ('admin', 'staff')", name="ck_users_access_level"),
    )

    op.create_table(
        "sessions",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])

    op.create_table(
        "flags",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("qbo_txn_id", sa.String(64), nullable=False),
        sa.Column("qbo_txn_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("details", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("related_txn_ids", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("explanation", sa.Text),
        sa.Column("sop_citation", sa.String(255)),
        sa.Column("dismiss_reason", sa.Text),
        sa.Column("reviewed_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", TS),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("rule_id", "qbo_txn_id", name="uq_flags_rule_txn"),
        sa.CheckConstraint("severity IN ('low', 'medium', 'high')", name="ck_flags_severity"),
        sa.CheckConstraint("status IN ('open', 'confirmed', 'dismissed')", name="ck_flags_status"),
    )
    op.create_index("ix_flags_rule_id", "flags", ["rule_id"])
    op.create_index("ix_flags_qbo_txn_id", "flags", ["qbo_txn_id"])

    op.create_table(
        "labels",
        sa.Column("qbo_txn_id", sa.String(64), primary_key=True),
        sa.Column("anomaly_type", sa.String(64), nullable=False),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "sop_indexes",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("encoder", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="building"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )
    # At most one active index at a time.
    op.create_index(
        "uq_sop_indexes_one_active",
        "sop_indexes",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "sop_chunks",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "index_id",
            UUID,
            sa.ForeignKey("sop_indexes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("doc_id", sa.String(128), nullable=False),
        sa.Column("doc_title", sa.String(255), nullable=False),
        sa.Column("section", sa.String(255)),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("embedding", Vector(768), nullable=False),
    )
    op.create_index("ix_sop_chunks_index_id", "sop_chunks", ["index_id"])
    op.execute(
        "CREATE INDEX ix_sop_chunks_embedding ON sop_chunks "
        "USING hnsw (embedding vector_cosine_ops)"
    )

    op.create_table(
        "jobs",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("progress_done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("progress_total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("message", sa.Text),
        sa.Column("result", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("started_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    for table in ("jobs", "sop_chunks", "sop_indexes", "labels", "flags", "sessions", "users"):
        op.drop_table(table)
