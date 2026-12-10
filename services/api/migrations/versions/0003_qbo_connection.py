"""qbo_connection: the connected QuickBooks company and its encrypted tokens

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "qbo_connection",
        sa.Column("id", sa.SmallInteger, primary_key=True, server_default="1"),
        sa.Column("realm_id", sa.String(32), nullable=False),
        sa.Column("company_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("environment", sa.String(16), nullable=False),
        sa.Column("access_token", sa.Text, nullable=False),
        sa.Column("access_token_expires_at", TS, nullable=False),
        sa.Column("refresh_token", sa.Text, nullable=False),
        sa.Column("refresh_token_expires_at", TS, nullable=False),
        sa.Column("connected_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("connected_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        # One company at a time.
        sa.CheckConstraint("id = 1", name="ck_qbo_connection_single_row"),
        sa.CheckConstraint(
            "environment IN ('sandbox', 'production')", name="ck_qbo_connection_environment"
        ),
    )


def downgrade() -> None:
    op.drop_table("qbo_connection")
