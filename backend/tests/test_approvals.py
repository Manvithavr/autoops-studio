from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
import pytest

from app.models.entities import ApprovalStatus, RunStatus, StepRunStatus
from app.routers.approvals import get_approval_by_token, submit_approval_decision
from app.schemas.entities import ApprovalDecisionRequest
from app.services.approvals import (
    generate_approval_token,
    hash_approval_token,
    is_approval_expired,
)


def test_generate_and_hash_approval_token():
    raw_1, hash_1 = generate_approval_token()
    raw_2, hash_2 = generate_approval_token()

    assert raw_1 != raw_2
    assert hash_1 != hash_2
    assert len(hash_1) == 64
    assert hash_approval_token(raw_1) == hash_1
    assert raw_1 != hash_1


def test_is_approval_expired():
    now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    assert is_approval_expired(None, now=now) is False
    assert is_approval_expired(now + timedelta(minutes=1), now=now) is False
    assert is_approval_expired(now, now=now) is True
    assert is_approval_expired(now - timedelta(seconds=1), now=now) is True


def _make_fake_db(approval, run, step_run):
    db = MagicMock()
    db.scalars.return_value.first.return_value = approval

    def _get(model, obj_id):
        if obj_id == run.id:
            return run
        if obj_id == step_run.id:
            return step_run
        return None

    db.get.side_effect = _get
    return db


def _make_fixture(status=ApprovalStatus.PENDING, used_at=None, expires_offset_minutes=30):
    raw_token, token_hash = generate_approval_token()
    run_id = uuid.uuid4()
    step_run_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    approval = SimpleNamespace(
        id=approval_id,
        run_id=run_id,
        step_run_id=step_run_id,
        status=status,
        token_hash=token_hash,
        used_at=used_at,
        assigned_to="manager@example.com",
        decided_by=None,
        decision_comment=None,
        decided_at=None,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=expires_offset_minutes),
    )
    run = SimpleNamespace(
        id=run_id,
        status=RunStatus.WAITING_APPROVAL,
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
    return raw_token, approval, run, step_run


def test_approve_resumes_next_step_and_records_audit():
    raw_token, approval, run, step_run = _make_fixture()
    db = _make_fake_db(approval, run, step_run)
    audit_calls = []
    fake_task = SimpleNamespace(id="celery-resume-123")

    with (
        patch("app.routers.approvals.append_audit_log", side_effect=lambda *a, **kw: audit_calls.append(kw)),
        patch("app.routers.approvals.process_workflow_run.delay", return_value=fake_task) as delay_mock,
    ):
        resp = submit_approval_decision(
            raw_token,
            ApprovalDecisionRequest(decision="approve", decided_by="alice@example.com", comment="Looks good"),
            db=db,
        )

    assert resp.approval_status == ApprovalStatus.APPROVED
    assert resp.run_status == RunStatus.RUNNING
    assert resp.resumed_task_id == "celery-resume-123"
    assert approval.used_at is not None
    assert step_run.status == StepRunStatus.COMPLETED
    assert step_run.output_payload["decision"] == "approved"
    delay_mock.assert_called_once_with(str(run.id), start_index=2)
    assert [c["action"] for c in audit_calls] == ["approval.approved", "step.completed"]
    db.commit.assert_called_once()


def test_reject_stops_run_without_resuming_celery():
    raw_token, approval, run, step_run = _make_fixture()
    db = _make_fake_db(approval, run, step_run)
    audit_calls = []

    with (
        patch("app.routers.approvals.append_audit_log", side_effect=lambda *a, **kw: audit_calls.append(kw)),
        patch("app.routers.approvals.process_workflow_run.delay") as delay_mock,
    ):
        resp = submit_approval_decision(
            raw_token,
            ApprovalDecisionRequest(decision="reject", decided_by="bob@example.com", comment="Too high"),
            db=db,
        )

    assert resp.approval_status == ApprovalStatus.REJECTED
    assert resp.run_status == RunStatus.CANCELLED
    assert resp.resumed_task_id is None
    assert approval.used_at is not None
    assert run.status == RunStatus.CANCELLED
    assert run.completed_at is not None
    delay_mock.assert_not_called()
    assert [c["action"] for c in audit_calls] == ["approval.rejected", "run.cancelled"]
    db.commit.assert_called_once()


def test_reused_approval_link_returns_409():
    raw_token, approval, run, step_run = _make_fixture(
        status=ApprovalStatus.APPROVED,
        used_at=datetime.now(timezone.utc),
    )
    db = _make_fake_db(approval, run, step_run)

    with pytest.raises(HTTPException) as exc_info:
        submit_approval_decision(
            raw_token,
            ApprovalDecisionRequest(decision="approve"),
            db=db,
        )
    assert exc_info.value.status_code == 409


def test_expired_approval_link_returns_410_and_audits():
    raw_token, approval, run, step_run = _make_fixture(expires_offset_minutes=-5)
    db = _make_fake_db(approval, run, step_run)
    audit_calls = []

    with patch("app.routers.approvals.append_audit_log", side_effect=lambda *a, **kw: audit_calls.append(kw)):
        with pytest.raises(HTTPException) as exc_info:
            submit_approval_decision(
                raw_token,
                ApprovalDecisionRequest(decision="approve"),
                db=db,
            )

    assert exc_info.value.status_code == 410
    assert approval.status == ApprovalStatus.EXPIRED
    assert approval.used_at is not None
    assert [c["action"] for c in audit_calls] == ["approval.expired"]
    db.commit.assert_called_once()


def test_valid_link_works_once_then_rejects_reuse_and_never_leaks_token():
    raw_token, approval, run, step_run = _make_fixture()
    run.workflow_id = uuid.uuid4()
    run.input_payload = {"total": 150000}
    db = _make_fake_db(approval, run, step_run)
    audit_calls = []
    fake_task = SimpleNamespace(id="celery-resume-once")

    with (
        patch("app.routers.approvals.append_audit_log", side_effect=lambda *a, **kw: audit_calls.append(kw)),
        patch("app.routers.approvals.process_workflow_run.delay", return_value=fake_task),
    ):
        first = submit_approval_decision(
            raw_token,
            ApprovalDecisionRequest(decision="approve", decided_by="manager@example.com"),
            db=db,
        )
        assert first.approval_status == ApprovalStatus.APPROVED

        # Re-submitting the exact same link must fail with 409 Conflict
        with pytest.raises(HTTPException) as exc_info:
            submit_approval_decision(
                raw_token,
                ApprovalDecisionRequest(decision="reject", decided_by="attacker@example.com"),
                db=db,
            )
        assert exc_info.value.status_code == 409

    # GET on the used link reports already_used=True and can_decide=False
    detail = get_approval_by_token(raw_token, db=db)
    assert detail.already_used is True
    assert detail.can_decide is False
    assert detail.status == ApprovalStatus.APPROVED

    # Neither the raw token nor its hash may appear in audit log entries
    serialized_audit = str(audit_calls)
    assert raw_token not in serialized_audit
    assert approval.token_hash not in serialized_audit


def test_get_expired_approval_link_disables_decisions():
    raw_token, approval, run, step_run = _make_fixture(expires_offset_minutes=-10)
    run.workflow_id = uuid.uuid4()
    run.input_payload = {"total": 200000}
    db = _make_fake_db(approval, run, step_run)

    detail = get_approval_by_token(raw_token, db=db)
    assert detail.expired is True
    assert detail.already_used is False
    assert detail.can_decide is False
    assert detail.status == ApprovalStatus.EXPIRED


def test_audit_log_never_stores_raw_token_in_approval_model():
    raw_token, token_hash = generate_approval_token()
    assert raw_token != token_hash
    from app.models.entities import Approval

    column_names = {col.name for col in Approval.__table__.columns}
    assert "token_hash" in column_names
    assert "token" not in column_names
    assert "raw_token" not in column_names
