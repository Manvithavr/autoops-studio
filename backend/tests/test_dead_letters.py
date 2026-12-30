from types import SimpleNamespace
import uuid
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
import pytest

from app import auth
from app.routers import dead_letters as dead_letters_router
from app.schemas.entities import DeadLetterResolveRequest


def _make_dead_letter(*, resolved: bool = False):
    return SimpleNamespace(
        id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        step_run_id=uuid.uuid4(),
        task_name="app.tasks.workflow_tasks.process_workflow_run",
        payload={"run_id": "test"},
        error_message="SMTP_HOST is not configured in environment.",
        traceback="Traceback...",
        retry_count=0,
        resolved=resolved,
        resolved_at=None,
    )


def _fake_db(entry):
    db = MagicMock()
    db.scalars.return_value.first.return_value = entry
    return db


def test_resolve_dead_letter_with_note_audits_and_marks_resolved():
    entry = _make_dead_letter(resolved=False)
    db = _fake_db(entry)
    audit_calls = []

    with patch(
        "app.routers.dead_letters.append_audit_log",
        side_effect=lambda *a, **kw: audit_calls.append(kw),
    ):
        result = dead_letters_router.resolve_dead_letter(
            entry.id,
            DeadLetterResolveRequest(note="Old test failure, fixed"),
            db=db,
            role="manager",
        )

    assert result.resolved is True
    assert result.resolved_at is not None
    assert len(audit_calls) == 1
    assert audit_calls[0]["entity_type"] == "dead_letter"
    assert audit_calls[0]["entity_id"] == entry.id
    assert audit_calls[0]["action"] == "dead_letter.resolved"
    assert audit_calls[0]["actor"] == "manager_key"
    assert audit_calls[0]["details"]["note"] == "Old test failure, fixed"
    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(entry)


def test_resolve_dead_letter_without_note_sets_note_none():
    entry = _make_dead_letter(resolved=False)
    db = _fake_db(entry)
    audit_calls = []

    with patch(
        "app.routers.dead_letters.append_audit_log",
        side_effect=lambda *a, **kw: audit_calls.append(kw),
    ):
        dead_letters_router.resolve_dead_letter(
            entry.id,
            DeadLetterResolveRequest(note="   "),
            db=db,
            role="admin",
        )

    assert entry.resolved is True
    assert audit_calls[0]["actor"] == "admin_key"
    assert audit_calls[0]["details"]["note"] is None


def test_resolve_already_resolved_returns_409():
    entry = _make_dead_letter(resolved=True)
    db = _fake_db(entry)

    with pytest.raises(HTTPException) as exc_info:
        dead_letters_router.resolve_dead_letter(
            entry.id,
            DeadLetterResolveRequest(note="again"),
            db=db,
            role="manager",
        )
    assert exc_info.value.status_code == 409


def test_resolve_missing_dead_letter_returns_404():
    db = _fake_db(None)

    with pytest.raises(HTTPException) as exc_info:
        dead_letters_router.resolve_dead_letter(
            uuid.uuid4(),
            DeadLetterResolveRequest(),
            db=db,
            role="manager",
        )
    assert exc_info.value.status_code == 404


def test_resolve_route_requires_manager_or_admin():
    for route in dead_letters_router.router.routes:
        if getattr(route, "path", None) == "/dead-letters/{dead_letter_id}/resolve":
            dep_calls = {dep.call for dep in route.dependant.dependencies}
            assert auth.require_manager_or_admin in dep_calls
            return
    raise AssertionError("POST /dead-letters/{dead_letter_id}/resolve route not found")
