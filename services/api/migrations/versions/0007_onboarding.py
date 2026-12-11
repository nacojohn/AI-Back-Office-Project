"""Onboarding checklists, one per user

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "onboarding",
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("answer", sa.Text, nullable=False),
        sa.Column("intro", sa.Text, nullable=False, server_default=""),
        sa.Column("items", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("sources", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("checked", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("model", sa.String(64)),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("onboarding")
