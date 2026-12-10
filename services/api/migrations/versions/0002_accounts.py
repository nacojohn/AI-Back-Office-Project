"""accounts: user names, invite codes, auth attempts for rate limiting

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("full_name", sa.String(120), nullable=False, server_default="")
    )
    op.add_column("users", sa.Column("last_sign_in_at", TS))
    # Emails are stored lowercased so the unique constraint is case-insensitive.
    op.create_check_constraint("ck_users_email_lower", "users", "email = lower(email)")

    op.create_table(
        "invite_codes",
        sa.Column("code", sa.String(32), primary_key=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("used_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("used_at", TS),
    )

    op.create_table(
        "auth_attempts",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("email", sa.String(320)),
        sa.Column("ip", sa.String(64)),
        sa.Column("succeeded", sa.Boolean, nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('sign_in', 'sign_up')", name="ck_auth_attempts_kind"),
    )
    op.create_index("ix_auth_attempts_email_time", "auth_attempts", ["email", "created_at"])
    op.create_index("ix_auth_attempts_ip_time", "auth_attempts", ["ip", "created_at"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_sessions_expires_at", table_name="sessions")
    op.drop_table("auth_attempts")
    op.drop_table("invite_codes")
    op.drop_constraint("ck_users_email_lower", "users", type_="check")
    op.drop_column("users", "last_sign_in_at")
    op.drop_column("users", "full_name")
