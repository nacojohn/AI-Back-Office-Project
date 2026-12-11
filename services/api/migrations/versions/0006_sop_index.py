"""SOP index: file list and build results, chunk code and link, settings, AI usage

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column(
        "sop_indexes", sa.Column("documents", sa.JSON, nullable=False, server_default="[]")
    )
    op.add_column(
        "sop_indexes", sa.Column("chunk_count", sa.Integer, nullable=False, server_default="0")
    )
    op.add_column("sop_indexes", sa.Column("error", sa.Text))
    op.add_column("sop_indexes", sa.Column("finished_at", TS))
    op.add_column("sop_chunks", sa.Column("sop_code", sa.String(16)))
    op.add_column("sop_chunks", sa.Column("doc_link", sa.String(512)))
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "ai_usage",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("provider", sa.String(16), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("requests", sa.Integer, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("ai_usage")
    op.drop_table("app_settings")
    op.drop_column("sop_chunks", "doc_link")
    op.drop_column("sop_chunks", "sop_code")
    op.drop_column("sop_indexes", "finished_at")
    op.drop_column("sop_indexes", "error")
    op.drop_column("sop_indexes", "chunk_count")
    op.drop_column("sop_indexes", "documents")
