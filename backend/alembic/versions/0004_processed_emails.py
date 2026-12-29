"""add processed_emails table for imap deduplication

Revision ID: 0004_processed_emails
Revises: 0003_approval_tokens
Create Date: 2026-12-21 00:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_processed_emails"
down_revision: str | None = "0003_approval_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "processed_emails",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workflow_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message_key", sa.String(length=255), nullable=False),
        sa.Column("uid", sa.String(length=64), nullable=True),
        sa.Column(
            "mailbox",
            sa.String(length=128),
            nullable=False,
            server_default=sa.text("'INBOX'"),
        ),
        sa.Column("subject", sa.String(length=512), nullable=True),
        sa.Column("sender", sa.String(length=255), nullable=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "workflow_id",
            "message_key",
            name="uq_processed_emails_workflow_message",
        ),
    )
    op.create_index(
        "ix_processed_emails_workflow_id", "processed_emails", ["workflow_id"]
    )
    op.create_index("ix_processed_emails_run_id", "processed_emails", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_processed_emails_run_id", table_name="processed_emails")
    op.drop_index("ix_processed_emails_workflow_id", table_name="processed_emails")
    op.drop_table("processed_emails")
