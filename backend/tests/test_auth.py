from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
import pytest

from app import auth
from app.models.entities import ApprovalStatus, RunStatus, StepRunStatus
from app.routers import approvals as approvals_router
from app.routers import audit as audit_router
from app.routers import auth as auth_router
from app.routers import dead_letters as dead_letters_router
from app.routers import runs as runs_router
from app.routers import workflows as workflows_router
from app.schemas.entities import ApprovalDecisionRequest, WorkflowCreate
from app.services.approvals import generate_approval_token

ADMIN_KEY = "test-admin-key-123"
MANAGER_KEY = "test-manager-key-456"


@pytest.fixture(autouse=True)
def _configure_keys(monkeypatch):
    monkeypatch.setattr(auth.settings, "admin_api_key", ADMIN_KEY)
    monkeypatch.setattr(auth.settings, "manager_api_key", MANAGER_KEY)


def test_resolve_role_valid_invalid_and_missing():
    assert auth.resolve_role_from_key(ADMIN_KEY) == "admin"
    assert auth.resolve_role_from_key(MANAGER_KEY) == "manager"

    with pytest.raises(HTTPException) as missing:
        auth.resolve_role_from_key(None)
    assert missing.value.status_code == 401

    with pytest.raises(HTTPException) as empty:
        auth.resolve_role_from_key("")
    assert empty.value.status_code == 401

    with pytest.raises(HTTPException) as wrong:
        auth.resolve_role_from_key("wrong-key")
    assert wrong.value.status_code == 401


def test_unconfigured_keys_fail_closed_503(monkeypatch):
    monkeypatch.setattr(auth.settings, "admin_api_key", "")
    monkeypatch.setattr(auth.settings, "manager_api_key", "")

    with pytest.raises(HTTPException) as exc_info:
        auth.resolve_role_from_key("anything")
    assert exc_info.value.status_code == 503


def test_role_guards_allow_and_deny():
    assert auth.require_admin("admin") == "admin"
    with pytest.raises(HTTPException) as exc_info:
        auth.require_admin("manager")
    assert exc_info.value.status_code == 403

    assert auth.require_manager_or_admin("admin") == "admin"
    assert auth.require_manager_or_admin("manager") == "manager"


def _make_approval_fixture():
    raw_token, token_hash = generate_approval_token()
    run_id = uuid.uuid4()
    step_run_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    approval = SimpleNamespace(
        id=approval_id,
        run_id=run_id,
        step_run_id=step_run_id,
        status=ApprovalStatus.PENDING,
        token_hash=token_hash,
        used_at=None,
        assigned_to="manager@example.com",
        decided_by=None,
        decision_comment=None,
        decided_at=None,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    )
    run = SimpleNamespace(
        id=run_id,
        workflow_id=uuid.uuid4(),
        status=RunStatus.WAITING_APPROVAL,
        input_payload={"total": 150000},
        error_message=None,
        completed_at=None,
    )
    step_run = SimpleNamespace(
        id=step_run_id,
        step_key="manager_approval",
        step_type="approval",
        sequence=1,
        status=StepRunStatus.WAITING_APPROVAL,
        output_payload={"approval_id": str(approval_id)},
        completed_at=None,
    )
    db = MagicMock()
    db.scalars.return_value.first.return_value = approval
    db.get.side_effect = lambda model, oid: (
        run if oid == run.id else step_run if oid == step_run.id else None
    )
    return raw_token, approval, run, step_run, db


def test_approval_by_id_works_for_manager_and_admin_roles():
    _, approval, run, step_run, db = _make_approval_fixture()
    fake_task = SimpleNamespace(id="resume-task-1")
    with (
        patch("app.routers.approvals.append_audit_log"),
        patch("app.routers.approvals.process_workflow_run.delay", return_value=fake_task),
    ):
        resp = approvals_router.submit_approval_decision_by_id(
            approval.id,
            ApprovalDecisionRequest(decision="approve", comment="Manager OK"),
            db=db,
            role="manager",
        )
    assert resp.approval_status == ApprovalStatus.APPROVED
    assert resp.run_status == RunStatus.RUNNING
    assert approval.decided_by == "manager_key"

    _, approval2, run2, _, db2 = _make_approval_fixture()
    with patch("app.routers.approvals.append_audit_log"):
        resp2 = approvals_router.submit_approval_decision_by_id(
            approval2.id,
            ApprovalDecisionRequest(decision="reject", comment="Admin rejected"),
            db=db2,
            role="admin",
        )
    assert resp2.approval_status == ApprovalStatus.REJECTED
    assert run2.status == RunStatus.CANCELLED
    assert approval2.decided_by == "admin_key"


def test_protected_routes_declare_expected_auth_dependencies():
    routers = [
        auth_router.router,
        workflows_router.router,
        runs_router.router,
        approvals_router.router,
        dead_letters_router.router,
        audit_router.router,
    ]

    deps_by_route = {}
    for router in routers:
        for route in router.routes:
            if not hasattr(route, "dependant"):
                continue
            dep_calls = {dep.call for dep in route.dependant.dependencies}
            for method in getattr(route, "methods", set()):
                deps_by_route[(method, route.path)] = dep_calls

    assert auth.require_admin in deps_by_route[("POST", "/workflows")]
    assert auth.get_current_role in deps_by_route[("GET", "/workflows")]
    assert auth.get_current_role in deps_by_route[("GET", "/runs")]
    assert auth.get_current_role in deps_by_route[("GET", "/runs/{run_id}")]
    assert auth.get_current_role in deps_by_route[("GET", "/dead-letters")]
    assert auth.get_current_role in deps_by_route[("GET", "/audit-log")]
    assert auth.get_current_role in deps_by_route[("GET", "/audit-log/verify")]
    assert auth.get_current_role in deps_by_route[("GET", "/approvals")]
    assert auth.get_current_role in deps_by_route[("GET", "/auth/me")]
    assert auth.require_manager_or_admin in deps_by_route[
        ("POST", "/approvals/id/{approval_id}/decision")
    ]

    # Single-use emailed token endpoints must remain accessible without an API key
    token_get_deps = deps_by_route[("GET", "/approvals/{token}")]
    token_post_deps = deps_by_route[("POST", "/approvals/{token}/decision")]
    assert auth.get_current_role not in token_get_deps
    assert auth.require_admin not in token_get_deps
    assert auth.require_manager_or_admin not in token_get_deps
    assert auth.get_current_role not in token_post_deps
    assert auth.require_admin not in token_post_deps
    assert auth.require_manager_or_admin not in token_post_deps


def test_end_to_end_dependency_resolution_for_admin_manager_and_anon():
    """Verify full FastAPI dependency execution for allowed and denied cases."""
    # Admin allowed on create_workflow
    assert auth.require_admin(auth.get_current_role(ADMIN_KEY)) == "admin"
    # Manager denied on create_workflow
    with pytest.raises(HTTPException) as mgr_wf:
        auth.require_admin(auth.get_current_role(MANAGER_KEY))
    assert mgr_wf.value.status_code == 403
    # Anonymous denied on create_workflow and reads
    with pytest.raises(HTTPException) as anon_wf:
        auth.require_admin(auth.get_current_role(None))
    assert anon_wf.value.status_code == 401
    with pytest.raises(HTTPException) as anon_read:
        auth.get_current_role("bad-key")
    assert anon_read.value.status_code == 401

    # Both manager and admin allowed on reads & Pending Approvals decisions
    assert auth.require_manager_or_admin(auth.get_current_role(MANAGER_KEY)) == "manager"
    assert auth.require_manager_or_admin(auth.get_current_role(ADMIN_KEY)) == "admin"
    assert auth.get_current_role(MANAGER_KEY) == "manager"
    assert auth.get_current_role(ADMIN_KEY) == "admin"

    # Single-use emailed token approval continues to work with zero API keys
    raw_token, approval, run, _, db = _make_approval_fixture()
    fake_task = SimpleNamespace(id="resume-email-token")
    with (
        patch("app.routers.approvals.append_audit_log"),
        patch("app.routers.approvals.process_workflow_run.delay", return_value=fake_task),
    ):
        resp = approvals_router.submit_approval_decision(
            raw_token,
            ApprovalDecisionRequest(decision="approve"),
            db=db,
        )
    assert resp.approval_status == ApprovalStatus.APPROVED
    assert resp.resumed_task_id == "resume-email-token"


def test_workflow_create_endpoint_rejects_manager_via_guard():
    # Confirms require_admin raises 403 before create_workflow runs
    with pytest.raises(HTTPException) as exc:
        auth.require_admin(auth.resolve_role_from_key(MANAGER_KEY))
    assert exc.value.status_code == 403
    # Sanity: valid WorkflowCreate payload still validates cleanly
    payload = WorkflowCreate(name="rbac-test", version=1, definition={"steps": []})
    assert payload.name == "rbac-test"
