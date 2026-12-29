"""block updates, deletes, and truncates on audit_log

Revision ID: 0005_audit_log_immutability
Revises: 0004_processed_emails
Create Date: 2026-12-29 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_audit_log_immutability"
down_revision: str | None = "0004_processed_emails"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'TRUNCATE' THEN
                RAISE EXCEPTION 'TRUNCATE is not allowed on audit_log (append-only table)';
            END IF;
            RAISE EXCEPTION '% is not allowed on audit_log (append-only table)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_log_no_update_delete ON audit_log;
        CREATE TRIGGER trg_audit_log_no_update_delete
        BEFORE UPDATE OR DELETE ON audit_log
        FOR EACH ROW
        EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_log_no_truncate ON audit_log;
        CREATE TRIGGER trg_audit_log_no_truncate
        BEFORE TRUNCATE ON audit_log
        FOR EACH STATEMENT
        EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_no_truncate ON audit_log;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_no_update_delete ON audit_log;")
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_log_mutation();")
