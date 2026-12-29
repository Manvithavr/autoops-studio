import smtplib
import socket
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.connectors.base import ConnectorError
from app.services.retries import (
    compute_backoff_seconds,
    is_temporary_error,
    resolve_retry_policy,
)


def _wrap_in_connector_error(cause: BaseException) -> ConnectorError:
    err = ConnectorError(str(cause))
    err.__cause__ = cause
    return err


def test_is_temporary_error_classifies_transient_and_permanent():
    assert is_temporary_error(TimeoutError("timed out")) is True
    assert is_temporary_error(ConnectionRefusedError("refused")) is True
    assert is_temporary_error(socket.gaierror("dns")) is True
    assert is_temporary_error(smtplib.SMTPServerDisconnected("bye")) is True
    assert is_temporary_error(smtplib.SMTPConnectError(421, b"try later")) is True
    assert is_temporary_error(smtplib.SMTPResponseException(450, b"mailbox busy")) is True

    # Wrapped inside ConnectorError
    assert is_temporary_error(_wrap_in_connector_error(TimeoutError("net"))) is True
    assert is_temporary_error(_wrap_in_connector_error(ValueError("bad input"))) is False

    # Permanent errors
    assert is_temporary_error(ValueError("bad value")) is False
    assert is_temporary_error(smtplib.SMTPAuthenticationError(535, b"auth failed")) is False
    assert is_temporary_error(smtplib.SMTPResponseException(550, b"no such user")) is False

    # SQLSTATE-style transient vs permanent DB errors
    transient_pg = type("OperationalError", (Exception,), {"pgcode": "40001"})("serialization")
    permanent_pg = type("ProgrammingError", (Exception,), {"pgcode": "42601"})("syntax error")
    assert is_temporary_error(transient_pg) is True
    assert is_temporary_error(permanent_pg) is False


def test_compute_backoff_seconds():
    assert compute_backoff_seconds(0, base_delay_seconds=2, max_delay_seconds=60) == 2
    assert compute_backoff_seconds(1, base_delay_seconds=2, max_delay_seconds=60) == 4
    assert compute_backoff_seconds(2, base_delay_seconds=2, max_delay_seconds=60) == 8
    assert compute_backoff_seconds(10, base_delay_seconds=2, max_delay_seconds=60) == 60
    assert compute_backoff_seconds(-1, base_delay_seconds=2, max_delay_seconds=60) == 2


def test_resolve_retry_policy():
    assert resolve_retry_policy(
        {}, default_max_retries=3, default_base_delay=2, default_max_delay=60
    ) == (3, 2, 60)
    assert resolve_retry_policy(
        {"retry": {"max_retries": 5, "base_delay_seconds": 1, "max_delay_seconds": 10}},
        default_max_retries=3,
        default_base_delay=2,
        default_max_delay=60,
    ) == (5, 1, 10)
    with pytest.raises(ValueError):
        resolve_retry_policy(
            {"retry": {"max_retries": -1}},
            default_max_retries=3,
            default_base_delay=2,
            default_max_delay=60,
        )


def _setup_task_mocks(*, existing_steps, step_defs):
    from app.models.entities import RunStatus

    run_id = uuid.uuid4()
    workflow = SimpleNamespace(
        id=uuid.uuid4(),
        name="retry-wf",
        version=1,
        definition={"steps": step_defs},
    )
    run = SimpleNamespace(
        id=run_id,
        workflow_id=workflow.id,
        workflow=workflow,
        status=RunStatus.RUNNING if existing_steps else RunStatus.PENDING,
        started_at=None,
        input_payload={"x": 1},
        output_payload=None,
        error_message=None,
        completed_at=None,
    )
    step_store = {s.id: s for s in existing_steps}

    db = MagicMock()
    call_count = {"scalars": 0}

    def _scalars(stmt):
        res = MagicMock()
        call_count["scalars"] += 1
        if call_count["scalars"] == 1:
            res.first.return_value = run
        else:
            res.all.return_value = sorted(step_store.values(), key=lambda s: s.sequence)
        return res

    db.scalars.side_effect = _scalars

    def _add(obj):
        if getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()
        if hasattr(obj, "step_key"):
            step_store[obj.id] = obj

    db.add.side_effect = _add
    db.get.side_effect = lambda model, oid: run if oid == run.id else step_store.get(oid)
    return db, run, step_store


def test_temporary_error_schedules_retry_without_repeating_completed_step():
    from app.models.entities import StepRunStatus
    from app.tasks import workflow_tasks

    done_step = SimpleNamespace(
        id=uuid.uuid4(),
        sequence=0,
        step_key="step_ok",
        step_type="database",
        status=StepRunStatus.COMPLETED,
        attempt=1,
        output_payload={"connector": "database", "rowcount": 1},
        error_message=None,
        completed_at=None,
    )
    db, run, _ = _setup_task_mocks(
        existing_steps=[done_step],
        step_defs=[
            {"key": "step_ok", "type": "database", "config": {"query": "SELECT 1"}},
            {
                "key": "step_flaky",
                "type": "smtp",
                "retry": {"max_retries": 2, "base_delay_seconds": 3, "max_delay_seconds": 30},
                "config": {"to": "a@b.com", "subject": "Hi", "body": "Body"},
            },
        ],
    )
    executed_connectors = []
    audit_actions = []

    def _fake_get_connector(ctype):
        conn = MagicMock()
        def _exec(cfg, ctx):
            executed_connectors.append(ctype)
            raise _wrap_in_connector_error(TimeoutError("temporary SMTP timeout"))
        conn.execute.side_effect = _exec
        return conn

    with (
        patch.object(workflow_tasks, "SessionLocal", return_value=db),
        patch.object(workflow_tasks, "get_connector", side_effect=_fake_get_connector),
        patch.object(
            workflow_tasks,
            "append_audit_log",
            side_effect=lambda *a, **kw: audit_actions.append(kw["action"]),
        ),
        patch.object(workflow_tasks.process_workflow_run, "apply_async") as apply_mock,
    ):
        result = workflow_tasks.process_workflow_run(str(run.id), start_index=0)

    assert executed_connectors == ["smtp"]  # step_ok was NOT repeated
    assert result["status"] == "retrying"
    assert result["retry_in_seconds"] == 3
    assert "step.retry_scheduled" in audit_actions
    assert "run.failed" not in audit_actions
    apply_mock.assert_called_once_with(args=[str(run.id), 1], countdown=3)


def test_exhausted_retries_creates_dead_letter_and_audits_failure():
    from app.models.entities import DeadLetter, RunStatus, StepRunStatus
    from app.tasks import workflow_tasks

    prev_failed = SimpleNamespace(
        id=uuid.uuid4(),
        sequence=0,
        step_key="step_flaky",
        step_type="smtp",
        status=StepRunStatus.FAILED,
        attempt=2,  # will become attempt 3 (retry_count = 2 == max_retries)
        output_payload=None,
        error_message="prev timeout",
        completed_at=None,
    )
    db, run, _ = _setup_task_mocks(
        existing_steps=[prev_failed],
        step_defs=[
            {
                "key": "step_flaky",
                "type": "smtp",
                "retry": {"max_retries": 2, "base_delay_seconds": 2, "max_delay_seconds": 60},
                "config": {"to": "a@b.com", "subject": "Hi", "body": "Body"},
            }
        ],
    )
    added_dead_letters = []
    audit_actions = []

    orig_add = db.add.side_effect
    def _track_add(obj):
        if isinstance(obj, DeadLetter):
            added_dead_letters.append(obj)
        orig_add(obj)
    db.add.side_effect = _track_add

    fake_conn = MagicMock()
    fake_conn.execute.side_effect = _wrap_in_connector_error(TimeoutError("still down"))

    with (
        patch.object(workflow_tasks, "SessionLocal", return_value=db),
        patch.object(workflow_tasks, "get_connector", return_value=fake_conn),
        patch.object(
            workflow_tasks,
            "append_audit_log",
            side_effect=lambda *a, **kw: audit_actions.append(kw["action"]),
        ),
        patch.object(workflow_tasks.process_workflow_run, "apply_async") as apply_mock,
    ):
        result = workflow_tasks.process_workflow_run(str(run.id), start_index=0)

    assert result["status"] == "failed"
    assert result["reason"] == "retries_exhausted"
    assert result["retry_count"] == 2
    assert run.status == RunStatus.FAILED
    assert prev_failed.attempt == 3
    assert len(added_dead_letters) == 1
    assert added_dead_letters[0].retry_count == 2
    assert "step.failed" in audit_actions
    assert "run.failed" in audit_actions
    apply_mock.assert_not_called()
