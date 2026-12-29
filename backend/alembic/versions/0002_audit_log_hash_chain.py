"""add hash chain columns to audit_log

Revision ID: 0002_audit_log_hash_chain
Revises: 0001_initial_schema
Create Date: 2026-12-21 00:05:00.000000

"""
from collections.abc import Sequence
from datetime import timezone
import hashlib
import json

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_audit_log_hash_chain"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GENESIS_HASH = "0" * 64


def _compute_hash(
    *,
    sequence: int,
    prev_hash: str,
    entity_type: str,
    entity_id,
    action: str,
    actor: str | None,
    details,
    created_at,
) -> str:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    material = {
        "sequence": sequence,
        "prev_hash": prev_hash,
        "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id is not None else None,
        "action": action,
        "actor": actor,
        "details": details if details is not None else {},
        "created_at": created_at.astimezone(timezone.utc).isoformat(),
    }
    canonical = json.dumps(
        material,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def upgrade() -> None:
    op.add_column("audit_log", sa.Column("sequence", sa.BigInteger(), nullable=True))
    op.add_column(
        "audit_log", sa.Column("prev_hash", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "audit_log", sa.Column("entry_hash", sa.String(length=64), nullable=True)
    )

    # Backfill any existing rows into a valid linear hash chain
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, entity_type, entity_id, action, actor, details, created_at "
            "FROM audit_log ORDER BY created_at ASC, id ASC"
        )
    ).mappings().all()

    prev_hash = GENESIS_HASH
    for seq, row in enumerate(rows, start=1):
        entry_hash = _compute_hash(
            sequence=seq,
            prev_hash=prev_hash,
            entity_type=row["entity_type"],
            entity_id=row["entity_id"],
            action=row["action"],
            actor=row["actor"],
            details=row["details"],
            created_at=row["created_at"],
        )
        bind.execute(
            sa.text(
                "UPDATE audit_log "
                "SET sequence = :sequence, prev_hash = :prev_hash, entry_hash = :entry_hash "
                "WHERE id = :id"
            ),
            {
                "id": row["id"],
                "sequence": seq,
                "prev_hash": prev_hash,
                "entry_hash": entry_hash,
            },
        )
        prev_hash = entry_hash

    op.alter_column("audit_log", "sequence", nullable=False)
    op.alter_column("audit_log", "prev_hash", nullable=False)
    op.alter_column("audit_log", "entry_hash", nullable=False)

    op.create_index("ix_audit_log_sequence", "audit_log", ["sequence"], unique=True)
    op.create_unique_constraint(
        "uq_audit_log_entry_hash", "audit_log", ["entry_hash"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_audit_log_entry_hash", "audit_log", type_="unique")
    op.drop_index("ix_audit_log_sequence", table_name="audit_log")

    op.drop_column("audit_log", "entry_hash")
    op.drop_column("audit_log", "prev_hash")
    op.drop_column("audit_log", "sequence")
