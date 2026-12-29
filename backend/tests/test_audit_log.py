from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import uuid
from unittest.mock import MagicMock

from app.routers.audit import verify_audit_log
from app.services.audit import GENESIS_HASH, compute_entry_hash, verify_audit_chain


def _build_chain(count: int = 3) -> list[SimpleNamespace]:
    base_time = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    entries: list[SimpleNamespace] = []
    prev_hash = GENESIS_HASH
    run_id = uuid.uuid4()

    for seq in range(1, count + 1):
        created_at = base_time + timedelta(seconds=seq)
        action = f"step_{seq}.completed"
        details = {"step": seq, "ok": True}
        entry_hash = compute_entry_hash(
            sequence=seq,
            prev_hash=prev_hash,
            entity_type="run",
            entity_id=run_id,
            action=action,
            actor="celery_worker",
            details=details,
            created_at=created_at,
        )
        entries.append(
            SimpleNamespace(
                id=uuid.uuid4(),
                sequence=seq,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
                entity_type="run",
                entity_id=run_id,
                action=action,
                actor="celery_worker",
                details=details,
                created_at=created_at,
            )
        )
        prev_hash = entry_hash

    return entries


def _fake_db(entries: list[SimpleNamespace]) -> MagicMock:
    db = MagicMock()
    db.scalars.return_value.all.return_value = entries
    return db


def test_verify_empty_chain_is_valid():
    result = verify_audit_chain(_fake_db([]))
    assert result.valid is True
    assert result.checked_entries == 0
    assert result.total_entries == 0
    assert result.broken_at_sequence is None
    assert result.broken_at_id is None


def test_verify_valid_chain_and_endpoint():
    entries = _build_chain(3)
    result = verify_audit_log(db=_fake_db(entries))
    assert result.valid is True
    assert result.checked_entries == 3
    assert result.total_entries == 3
    assert result.broken_at_sequence is None
    assert result.broken_at_id is None


def test_detects_tampered_action_field():
    entries = _build_chain(3)
    entries[1].action = "tampered.action"

    result = verify_audit_chain(_fake_db(entries))
    assert result.valid is False
    assert result.checked_entries == 1
    assert result.total_entries == 3
    assert result.broken_at_sequence == 2
    assert result.broken_at_id == entries[1].id
    assert result.actual_hash == entries[1].entry_hash
    assert result.expected_hash != result.actual_hash
    assert "recomputed SHA-256" in (result.reason or "")


def test_detects_tampered_details_json():
    entries = _build_chain(3)
    entries[0].details = {"step": 1, "ok": False}

    result = verify_audit_chain(_fake_db(entries))
    assert result.valid is False
    assert result.checked_entries == 0
    assert result.broken_at_sequence == 1
    assert result.broken_at_id == entries[0].id


def test_detects_tampered_prev_hash_link():
    entries = _build_chain(3)
    bad_prev = "f" * 64
    entries[2].prev_hash = bad_prev

    result = verify_audit_chain(_fake_db(entries))
    assert result.valid is False
    assert result.checked_entries == 2
    assert result.broken_at_sequence == 3
    assert result.broken_at_id == entries[2].id
    assert result.expected_hash == entries[1].entry_hash
    assert result.actual_hash == bad_prev
    assert "prev_hash" in (result.reason or "")


def test_detects_recomputed_entry_breaking_next_link():
    entries = _build_chain(3)
    entries[1].action = "rewritten.action"
    entries[1].entry_hash = compute_entry_hash(
        sequence=entries[1].sequence,
        prev_hash=entries[1].prev_hash,
        entity_type=entries[1].entity_type,
        entity_id=entries[1].entity_id,
        action=entries[1].action,
        actor=entries[1].actor,
        details=entries[1].details,
        created_at=entries[1].created_at,
    )

    result = verify_audit_chain(_fake_db(entries))
    assert result.valid is False
    assert result.checked_entries == 2
    assert result.broken_at_sequence == 3
    assert result.broken_at_id == entries[2].id
    assert result.expected_hash == entries[1].entry_hash
    assert result.actual_hash == entries[2].prev_hash


def test_detects_deleted_middle_entry():
    entries = _build_chain(3)
    remaining = [entries[0], entries[2]]

    result = verify_audit_chain(_fake_db(remaining))
    assert result.valid is False
    assert result.checked_entries == 1
    assert result.total_entries == 2
    assert result.broken_at_sequence == 3
    assert result.broken_at_id == entries[2].id
    assert result.reason == "Expected sequence 2, found 3."


def test_detects_deleted_first_entry():
    entries = _build_chain(3)
    remaining = [entries[1], entries[2]]

    result = verify_audit_chain(_fake_db(remaining))
    assert result.valid is False
    assert result.checked_entries == 0
    assert result.total_entries == 2
    assert result.broken_at_sequence == 2
    assert result.broken_at_id == entries[1].id
    assert result.reason == "Expected sequence 1, found 2."


def test_detects_tampered_genesis_prev_hash():
    entries = _build_chain(2)
    entries[0].prev_hash = "1" * 64

    result = verify_audit_chain(_fake_db(entries))
    assert result.valid is False
    assert result.checked_entries == 0
    assert result.broken_at_sequence == 1
    assert result.broken_at_id == entries[0].id
    assert result.expected_hash == GENESIS_HASH
    assert result.actual_hash == "1" * 64


def test_migration_defines_append_only_triggers():
    migration_path = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "0005_audit_log_immutability.py"
    )
    source = migration_path.read_text(encoding="utf-8")
    assert "BEFORE UPDATE OR DELETE ON audit_log" in source
    assert "BEFORE TRUNCATE ON audit_log" in source
    assert "prevent_audit_log_mutation" in source
    assert "DROP TRIGGER IF EXISTS trg_audit_log_no_update_delete ON audit_log" in source
    assert "DROP TRIGGER IF EXISTS trg_audit_log_no_truncate ON audit_log" in source
