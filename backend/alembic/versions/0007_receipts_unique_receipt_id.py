"""deduplicate receipts and add unique constraint on receipt_id

Revision ID: 0007_receipts_unique_receipt_id
Revises: 0006_receipts
Create Date: 2026-12-30 00:30:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_receipts_unique_receipt_id"
down_revision: str | None = "0006_receipts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Remove existing duplicates, keeping the earliest row per receipt_id
    op.execute(
        """
        DELETE FROM receipts
        WHERE id IN (
            SELECT id
            FROM (
                SELECT
                    id,
                    ROW_NUMBER() OVER (
                        PARTITION BY receipt_id
                        ORDER BY created_at ASC, id ASC
                    ) AS row_num
                FROM receipts
            ) ranked
            WHERE ranked.row_num > 1
        );
        """
    )
    op.create_unique_constraint(
        "uq_receipts_receipt_id",
        "receipts",
        ["receipt_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_receipts_receipt_id", "receipts", type_="unique")
