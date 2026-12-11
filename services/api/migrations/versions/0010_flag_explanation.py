"""flags: the cached explanation's next steps, sources, model, time and SOP index

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("flags", sa.Column("next_steps", sa.JSON, nullable=False, server_default="[]"))
    op.add_column(
        "flags", sa.Column("explained_sources", sa.JSON, nullable=False, server_default="[]")
    )
    op.add_column("flags", sa.Column("explained_by", sa.String(64)))
    op.add_column("flags", sa.Column("explained_at", sa.DateTime(timezone=True)))
    op.add_column(
        "flags",
        sa.Column(
            "explained_index",
            sa.Uuid,
            sa.ForeignKey("sop_indexes.id", ondelete="SET NULL", name="fk_flags_explained_index"),
        ),
    )


def downgrade() -> None:
    op.drop_constraint("fk_flags_explained_index", "flags", type_="foreignkey")
    for column in ("explained_index", "explained_at", "explained_by", "explained_sources"):
        op.drop_column("flags", column)
    op.drop_column("flags", "next_steps")
