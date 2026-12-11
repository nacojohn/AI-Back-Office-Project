"""flags: one per check and QuickBooks transaction, type included (Ids are unique per
type only)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_flags_rule_txn", "flags", type_="unique")
    op.create_unique_constraint(
        "uq_flags_rule_txn", "flags", ["rule_id", "qbo_txn_type", "qbo_txn_id"]
    )
    op.create_index("ix_flags_status", "flags", ["status"])


def downgrade() -> None:
    op.drop_index("ix_flags_status", "flags")
    op.drop_constraint("uq_flags_rule_txn", "flags", type_="unique")
    op.create_unique_constraint("uq_flags_rule_txn", "flags", ["rule_id", "qbo_txn_id"])
