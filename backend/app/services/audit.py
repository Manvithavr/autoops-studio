import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.entities import AuditLog
from app.schemas.entities import AuditVerificationResult

GENESIS_HASH = "0" * 64
# Fixed 64-bit key used with pg_advisory_xact_lock to serialize audit chain appends
_AUDIT_CHAIN_LOCK_KEY = 48271001


def compute_entry_hash(
    *,
    sequence: int,
    prev_hash: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    action: str,
    actor: str | None,
    details: dict[str, Any],
    created_at: datetime,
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
        "details": details,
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


def append_audit_log(
    db: Session,
    *,
    entity_type: str,
    entity_id: uuid.UUID | None,
    action: str,
    actor: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an entry linked to the previous entry's SHA-256 hash.

    Caller owns the transaction commit/rollback. On PostgreSQL, an advisory
    transaction lock prevents concurrent writers from forking the chain.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _AUDIT_CHAIN_LOCK_KEY})

    last_entry = db.scalars(
        select(AuditLog).order_by(AuditLog.sequence.desc()).limit(1)
    ).first()

    sequence = 1 if last_entry is None else last_entry.sequence + 1
    prev_hash = GENESIS_HASH if last_entry is None else last_entry.entry_hash
    normalized_details = details if details is not None else {}
    created_at = datetime.now(timezone.utc)

    entry_hash = compute_entry_hash(
        sequence=sequence,
        prev_hash=prev_hash,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
        details=normalized_details,
        created_at=created_at,
    )

    entry = AuditLog(
        sequence=sequence,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
        details=normalized_details,
        created_at=created_at,
    )
    db.add(entry)
    db.flush()
    return entry


def verify_audit_chain(db: Session) -> AuditVerificationResult:
    entries = db.scalars(select(AuditLog).order_by(AuditLog.sequence.asc())).all()
    total_entries = len(entries)
    expected_prev_hash = GENESIS_HASH
    expected_sequence = 1

    for entry in entries:
        if entry.sequence != expected_sequence:
            return AuditVerificationResult(
                valid=False,
                checked_entries=expected_sequence - 1,
                total_entries=total_entries,
                broken_at_sequence=entry.sequence,
                broken_at_id=entry.id,
                reason=f"Expected sequence {expected_sequence}, found {entry.sequence}.",
            )
        if entry.prev_hash != expected_prev_hash:
            return AuditVerificationResult(
                valid=False,
                checked_entries=expected_sequence - 1,
                total_entries=total_entries,
                broken_at_sequence=entry.sequence,
                broken_at_id=entry.id,
                expected_hash=expected_prev_hash,
                actual_hash=entry.prev_hash,
                reason="prev_hash does not match previous entry_hash.",
            )
        recomputed = compute_entry_hash(
            sequence=entry.sequence,
            prev_hash=entry.prev_hash,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            action=entry.action,
            actor=entry.actor,
            details=entry.details,
            created_at=entry.created_at,
        )
        if entry.entry_hash != recomputed:
            return AuditVerificationResult(
                valid=False,
                checked_entries=expected_sequence - 1,
                total_entries=total_entries,
                broken_at_sequence=entry.sequence,
                broken_at_id=entry.id,
                expected_hash=recomputed,
                actual_hash=entry.entry_hash,
                reason="entry_hash does not match recomputed SHA-256 hash.",
            )
        expected_prev_hash = entry.entry_hash
        expected_sequence += 1

    return AuditVerificationResult(
        valid=True,
        checked_entries=total_entries,
        total_entries=total_entries,
    )
