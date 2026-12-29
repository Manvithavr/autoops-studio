"""add token_hash and used_at to approvals

Revision ID: 0003_approval_tokens
Revises: 0002_audit_log_hash_chain
Create Date: 2026-12-21 00:20:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_approval_tokens"
down_revision: str | None = "0002_audit_log_hash_chain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_approvals_token_hash", "approvals", ["token_hash"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_approvals_token_hash", "approvals", type_="unique")
    op.drop_column("approvals", "used_at")
    op.drop_column("approvals", "token_hash")
