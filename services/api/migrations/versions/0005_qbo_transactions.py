"""qbo_transactions: the cached copy of QuickBooks, and how far it is synced

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("qbo_connection", sa.Column("synced_through", TS))
    op.create_table(
        "qbo_transactions",
        sa.Column("qbo_type", sa.String(32), primary_key=True),
        sa.Column("qbo_id", sa.String(64), primary_key=True),
        sa.Column("txn_id", sa.String(64)),
        sa.Column("txn_date", sa.Date),
        sa.Column("due_date", sa.Date),
        sa.Column("doc_number", sa.String(64)),
        sa.Column("party_type", sa.String(16)),
        sa.Column("party_id", sa.String(64)),
        sa.Column("party_name", sa.String(255)),
        sa.Column("category", sa.String(255)),
        sa.Column("amount", sa.Numeric(14, 2)),
        sa.Column("payment_method", sa.String(32)),
        sa.Column("entered_by", sa.String(120)),
        sa.Column("approved_by", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("linked", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("sync_token", sa.String(32)),
        sa.Column("qbo_created_at", TS),
        sa.Column("qbo_updated_at", TS),
        sa.Column("deleted_at", TS),
        sa.Column("data", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("cached_at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_qbo_transactions_txn_id", "qbo_transactions", ["txn_id"])
    op.create_index("ix_qbo_transactions_txn_date", "qbo_transactions", ["txn_date"])


def downgrade() -> None:
    op.drop_table("qbo_transactions")
    op.drop_column("qbo_connection", "synced_through")
