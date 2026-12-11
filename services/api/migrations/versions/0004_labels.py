"""labels: the answer key, keyed by template txn_id and QuickBooks type and Id

The table from 0001 had no rows yet (nothing wrote to it), so it is rebuilt.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.drop_table("labels")
    op.create_table(
        "labels",
        sa.Column("txn_id", sa.String(64), primary_key=True),
        sa.Column("qbo_txn_type", sa.String(32), nullable=False),
        sa.Column("qbo_txn_id", sa.String(64), nullable=False),
        sa.Column("label", sa.String(16), nullable=False),
        sa.Column("anomaly_type", sa.String(64)),
        sa.Column("related", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("qbo_txn_type", "qbo_txn_id", name="uq_labels_qbo_txn"),
        sa.CheckConstraint("label IN ('anomaly', 'decoy')", name="ck_labels_label"),
        sa.CheckConstraint(
            "(label = 'anomaly') = (anomaly_type IS NOT NULL)", name="ck_labels_anomaly_type"
        ),
    )


def downgrade() -> None:
    op.drop_table("labels")
    op.create_table(
        "labels",
        sa.Column("qbo_txn_id", sa.String(64), primary_key=True),
        sa.Column("anomaly_type", sa.String(64), nullable=False),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )
