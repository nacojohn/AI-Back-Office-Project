"""flags: the reviewer's note, for a confirmation as well as a dismissal

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("flags", "dismiss_reason", new_column_name="review_note")


def downgrade() -> None:
    op.alter_column("flags", "review_note", new_column_name="dismiss_reason")
