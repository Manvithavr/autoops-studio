"""End-to-end workflow tests covering webhook, rules, approval, actions, retries, and audit log.

Uses an in-memory stateful fake session paired with a real SQLite receipts table so
every test runs fast and deterministically inside `pytest` with zero external services.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import random
from types import SimpleNamespace
import uuid
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, text

from app.connectors.base import ConnectorError
from app.connectors.database import DatabaseConnector
from app.models.entities import (
    Approval,
    ApprovalStatus,
    AuditLog,
    DeadLetter,
    Run,
    RunStatus,
    StepRun,
    StepRunStatus,
    Workflow,
)
from app.routers.approvals import submit_approval_decision
from app.routers.audit import verify_audit_log
from app.routers.webhooks import trigger_workflow_webhook
from app.schemas.entities import ApprovalDecisionRequest
from app.services import audit as audit_service
from app.services.approvals import hash_approval_token
from app.tasks import workflow_tasks


def _generate_synthetic_receipts(count: int = 4, seed: int = 7) -> list[dict]:
    """Generate synthetic CORD-shaped receipts with a guaranteed mix of small and large totals."""
    rng = random.Random(seed)
    vendors = ["Kopi Kenangan", "Warung Padang", "Grand Hyatt Catering", "Acme Cloud"]
    receipts: list[dict] = []
    for i in range(1, count + 1):
        is_large = i % 2 == 0
        subtotal = float(120000 + rng.randint(1, 5) * 20000) if is_large else float(20000 + i * 10000)
        tax = round(subtotal * 0.10, 2)
        total = round(subtotal + tax, 2)
        vendor = rng.choice(vendors)
        payload = {
            "receipt_id": f"E2E-{uuid.uuid4().hex[:8]}-{i:04d}",
            "source": "generated",
            "vendor": vendor,
            "date": "2026-12-30",
            "currency": "IDR",
            "subtotal": subtotal,
            "tax": tax,
            "total": total,
            "item_count": rng.randint(1, 3),
        }
        payload["raw_json"] = json.dumps(payload)
        receipts.append(payload)
    return receipts


class _FakeScalarsResult:
    def __init__(self, items):
        self._items = list(items)

    def first(self):
        return self._items[0] if self._items else None

    def all(self):
        return list(self._items)


class _InMemoryStore:
    """Minimal in-memory database supporting Workflow, Run, StepRun, Approval, AuditLog, DeadLetter."""

    def __init__(self) -> None:
        self.workflows: dict[uuid.UUID, Workflow] = {}
        self.runs: dict[uuid.UUID, Run] = {}
        self.step_runs: dict[uuid.UUID, StepRun] = {}
        self.approvals: dict[uuid.UUID, Approval] = {}
        self.audit_logs: list[AuditLog] = []
        self.dead_letters: list[DeadLetter] = []

    def make_session(self) -> MagicMock:
        db = MagicMock()
        db.get_bind.return_value.dialect.name = "sqlite"

        def _add(obj):
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()
            if isinstance(obj, Workflow):
                self.workflows[obj.id] = obj
            elif isinstance(obj, Run):
                self.runs[obj.id] = obj
            elif isinstance(obj, StepRun):
                self.step_runs[obj.id] = obj
            elif isinstance(obj, Approval):
                self.approvals[obj.id] = obj
            elif isinstance(obj, AuditLog):
                if obj not in self.audit_logs:
                    self.audit_logs.append(obj)
            elif isinstance(obj, DeadLetter):
                if obj not in self.dead_letters:
                    self.dead_letters.append(obj)

        def _get(model, obj_id):
            if model is Workflow:
                return self.workflows.get(obj_id)
            if model is Run:
                return self.runs.get(obj_id)
            if model is StepRun:
                return self.step_runs.get(obj_id)
            if model is Approval:
                return self.approvals.get(obj_id)
            return None

        def _scalars(stmt):
            compiled = str(stmt)
            params = stmt.compile().params

            if "FROM runs" in compiled:
                run_id = next(iter(params.values()), None)
                run = self.runs.get(run_id)
                if run is not None and getattr(run, "workflow", None) is None:
                    run.workflow = self.workflows.get(run.workflow_id)
                return _FakeScalarsResult([run] if run is not None else [])

            if "FROM step_runs" in compiled:
                run_id = next(iter(params.values()), None)
                steps = [s for s in self.step_runs.values() if s.run_id == run_id]
                steps.sort(key=lambda s: s.sequence)
                return _FakeScalarsResult(steps)

            if "FROM approvals" in compiled:
                if "token_hash" in compiled:
                    token_hash = next(iter(params.values()), None)
                    matches = [a for a in self.approvals.values() if a.token_hash == token_hash]
                    return _FakeScalarsResult(matches)
                approval_id = next(iter(params.values()), None)
                app_obj = self.approvals.get(approval_id)
                return _FakeScalarsResult([app_obj] if app_obj is not None else [])

            if "FROM audit_log" in compiled:
                ordered = sorted(self.audit_logs, key=lambda e: e.sequence, reverse="DESC" in compiled)
                return _FakeScalarsResult(ordered)

            return _FakeScalarsResult([])

        def _refresh(obj):
            if isinstance(obj, Run) and getattr(obj, "workflow", None) is None:
                obj.workflow = self.workflows.get(obj.workflow_id)

        db.add.side_effect = _add
        db.get.side_effect = _get
        db.scalars.side_effect = _scalars
        db.refresh.side_effect = _refresh
        db.flush.return_value = None
        db.commit.return_value = None
        db.rollback.return_value = None
        db.close.return_value = None
        return db


def _make_receipts_sqlite_engine():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE receipts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_id TEXT NOT NULL UNIQUE,
                    source TEXT,
                    total NUMERIC,
                    subtotal NUMERIC,
                    tax NUMERIC,
                    item_count INTEGER NOT NULL DEFAULT 0,
                    raw_fields TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
        )
    return engine


def _build_workflow_definition(*, with_retries: bool = False) -> dict:
    db_step = {
        "key": "save_receipt_to_db",
        "type": "database",
        "rule": "auto_save",
        "config": {
            "query": (
                "INSERT INTO receipts "
                "(receipt_id, source, total, subtotal, tax, item_count, raw_fields) "
                "VALUES (:receipt_id, :source, :total, :subtotal, :tax, :item_count, :raw_fields) "
                "ON CONFLICT (receipt_id) DO NOTHING"
            ),
            "params": {
                "receipt_id": "{{receipt_id}}",
                "source": "{{source}}",
                "total": "{{total}}",
                "subtotal": "{{subtotal}}",
                "tax": "{{tax}}",
                "item_count": "{{item_count}}",
                "raw_fields": "{{raw_json}}",
            },
        },
    }
    if with_retries:
        db_step["retry"] = {
            "max_retries": 2,
            "base_delay_seconds": 1,
            "max_delay_seconds": 4,
        }

    return {
        "rules": [
            {
                "name": "needs_approval",
                "condition": {"field": "total", "op": "gt", "value": 100000},
            },
            {
                "name": "auto_save",
                "condition": {"not": {"field": "total", "op": "gt", "value": 100000}},
            },
        ],
        "steps": [
            {"key": "validate_receipt", "type": "task"},
            {
                "key": "manager_approval",
                "type": "approval",
                "rule": "needs_approval",
                "retry": {"max_retries": 2, "base_delay_seconds": 1, "max_delay_seconds": 4},
                "config": {
                    "to": "manager@example.com",
                    "subject": "Approve {{receipt_id}} ({{total}} {{currency}})",
                    "body": "Review receipt {{receipt_id}}.",
                    "expires_minutes": 60,
                },
            },
            db_step,
        ],
    }


def _make_workflow(store: _InMemoryStore, definition: dict) -> Workflow:
    wf = Workflow(
        id=uuid.uuid4(),
        name="e2e-receipt-routing",
        description="End-to-end test workflow",
        version=1,
        definition=definition,
        is_active=True,
    )
    store.workflows[wf.id] = wf
    return wf


def test_e2e_small_and_large_receipts_webhook_rules_approval_actions_and_audit():
    store = _InMemoryStore()
    sqlite_engine = _make_receipts_sqlite_engine()
    db_connector = DatabaseConnector(engine=sqlite_engine)
    wf = _make_workflow(store, _build_workflow_definition())
    sent_emails: list[dict] = []
    queued_tasks: list[tuple[str, int]] = []

    class _FakeSMTPConnector:
        def execute(self, config, context):
            sent_emails.append({"to": config["to"], "url": context["approval_url"], "subject": config["subject"]})
            return {"connector": "smtp", "sent": True, "to": [config["to"]]}

    def _get_connector(ctype: str):
        if ctype == "smtp":
            return _FakeSMTPConnector()
        if ctype == "database":
            return db_connector
        raise AssertionError(f"Unexpected connector {ctype}")

    def _fake_delay(run_id: str, start_index: int = 0):
        queued_tasks.append((run_id, start_index))
        return SimpleNamespace(id=f"task-{len(queued_tasks)}")

    receipts = _generate_synthetic_receipts(count=4, seed=42)
    small_receipts = [r for r in receipts if r["total"] <= 100000]
    large_receipts = [r for r in receipts if r["total"] > 100000]
    assert len(small_receipts) == 2 and len(large_receipts) == 2

    with (
        patch.object(workflow_tasks, "SessionLocal", side_effect=store.make_session),
        patch.object(workflow_tasks, "get_connector", side_effect=_get_connector),
        patch("app.routers.webhooks.process_workflow_run.delay", side_effect=_fake_delay),
        patch("app.routers.approvals.process_workflow_run.delay", side_effect=_fake_delay),
    ):
        # 1. Trigger all 4 generated receipts through the webhook and run Celery task
        run_ids_by_receipt: dict[str, uuid.UUID] = {}
        for receipt in receipts:
            trig = trigger_workflow_webhook(wf.id, payload=receipt, db=store.make_session())
            run_ids_by_receipt[receipt["receipt_id"]] = trig.run_id
            assert trig.status == RunStatus.PENDING
            task_run_id, start_idx = queued_tasks.pop(0)
            workflow_tasks.process_workflow_run(task_run_id, start_index=start_idx)

        # 2. Small receipts completed and saved in SQLite
        for receipt in small_receipts:
            run = store.runs[run_ids_by_receipt[receipt["receipt_id"]]]
            assert run.status == RunStatus.COMPLETED

        # Re-sending the same small receipt stays idempotent (still 1 row)
        dup_trig = trigger_workflow_webhook(wf.id, payload=small_receipts[0], db=store.make_session())
        task_run_id, start_idx = queued_tasks.pop(0)
        workflow_tasks.process_workflow_run(task_run_id, start_index=start_idx)
        assert store.runs[dup_trig.run_id].status == RunStatus.COMPLETED

        with sqlite_engine.connect() as conn:
            rows = conn.execute(text("SELECT receipt_id FROM receipts ORDER BY receipt_id")).all()
        assert len(rows) == 2

        # 3. Large receipts paused at waiting_approval with emailed tokens
        assert len(sent_emails) == 2
        for receipt in large_receipts:
            run = store.runs[run_ids_by_receipt[receipt["receipt_id"]]]
            assert run.status == RunStatus.WAITING_APPROVAL

        # 4. Approve first large receipt via its single-use emailed token -> resumes & completes
        approve_token = sent_emails[0]["url"].rsplit("/approvals/", 1)[-1]
        approve_resp = submit_approval_decision(
            approve_token,
            ApprovalDecisionRequest(decision="approve", decided_by="manager@example.com", comment="OK"),
            db=store.make_session(),
        )
        assert approve_resp.approval_status == ApprovalStatus.APPROVED
        task_run_id, start_idx = queued_tasks.pop(0)
        workflow_tasks.process_workflow_run(task_run_id, start_index=start_idx)
        assert store.runs[approve_resp.run_id].status == RunStatus.COMPLETED

        # Re-using the same approval link is rejected with 409 Conflict
        with pytest.raises(HTTPException) as reuse_exc:
            submit_approval_decision(
                approve_token,
                ApprovalDecisionRequest(decision="reject"),
                db=store.make_session(),
            )
        assert reuse_exc.value.status_code == 409

        # 5. Reject second large receipt -> run cancelled, no Celery resume
        reject_token = sent_emails[1]["url"].rsplit("/approvals/", 1)[-1]
        reject_resp = submit_approval_decision(
            reject_token,
            ApprovalDecisionRequest(decision="reject", decided_by="manager@example.com", comment="Over budget"),
            db=store.make_session(),
        )
        assert reject_resp.approval_status == ApprovalStatus.REJECTED
        assert reject_resp.resumed_task_id is None
        assert store.runs[reject_resp.run_id].status == RunStatus.CANCELLED
        assert queued_tasks == []

    # 6. Verify entire hash-chained audit log is intact and never contains raw tokens
    verification = verify_audit_log(db=store.make_session())
    assert verification.valid is True
    assert verification.checked_entries == verification.total_entries > 0
    actions = {entry.action for entry in store.audit_logs}
    assert {
        "run.triggered",
        "run.started",
        "rule.evaluated",
        "step.started",
        "step.completed",
        "step.skipped",
        "approval.requested",
        "approval.approved",
        "approval.rejected",
        "run.resumed",
        "run.cancelled",
        "run.completed",
    }.issubset(actions)
    serialized_audit = str([e.details for e in store.audit_logs])
    assert approve_token not in serialized_audit
    assert reject_token not in serialized_audit
    assert hash_approval_token(approve_token) not in serialized_audit

    # 7. Tampering with a single entry is detected at the exact sequence
    store.audit_logs[3].action = "tampered.action"
    tampered_check = audit_service.verify_audit_chain(store.make_session())
    assert tampered_check.valid is False
    assert tampered_check.broken_at_sequence == store.audit_logs[3].sequence


def test_e2e_retry_on_temporary_error_succeeds_without_repeating_completed_steps():
    store = _InMemoryStore()
    sqlite_engine = _make_receipts_sqlite_engine()
    db_connector = DatabaseConnector(engine=sqlite_engine)
    wf = _make_workflow(store, _build_workflow_definition(with_retries=True))
    receipt = _generate_synthetic_receipts(count=1, seed=1)[0]
    assert receipt["total"] <= 100000

    db_calls = {"count": 0}
    scheduled_retries: list[tuple[list, int]] = []

    class _FlakyDBConnector:
        def execute(self, config, context):
            db_calls["count"] += 1
            if db_calls["count"] == 1:
                err = ConnectorError("temporary db timeout")
                err.__cause__ = TimeoutError("connection timed out")
                raise err
            return db_connector.execute(config, context)

    def _fake_apply_async(args, countdown):
        scheduled_retries.append((args, countdown))
        return SimpleNamespace(id="retry-task-1")

    with (
        patch.object(workflow_tasks, "SessionLocal", side_effect=store.make_session),
        patch.object(workflow_tasks, "get_connector", return_value=_FlakyDBConnector()),
        patch("app.routers.webhooks.process_workflow_run.delay", return_value=SimpleNamespace(id="t1")),
        patch.object(workflow_tasks.process_workflow_run, "apply_async", side_effect=_fake_apply_async),
    ):
        trig = trigger_workflow_webhook(wf.id, payload=receipt, db=store.make_session())
        # First attempt fails transiently on database step and schedules backoff retry
        first_res = workflow_tasks.process_workflow_run(str(trig.run_id), start_index=0)
        assert first_res["status"] == "retrying"
        assert first_res["retry_in_seconds"] == 1
        assert len(scheduled_retries) == 1

        # Retry resumes at the failed step index and succeeds without repeating validate_receipt
        retry_args, _ = scheduled_retries[0]
        second_res = workflow_tasks.process_workflow_run(*retry_args)
        assert second_res["status"] == "completed"

    validate_steps = [s for s in store.step_runs.values() if s.step_key == "validate_receipt"]
    save_steps = [s for s in store.step_runs.values() if s.step_key == "save_receipt_to_db"]
    assert len(validate_steps) == 1 and validate_steps[0].attempt == 1
    assert len(save_steps) == 1 and save_steps[0].attempt == 2
    assert store.dead_letters == []

    # Audit log contains retry event and remains hash-chain valid
    assert any(e.action == "step.retry_scheduled" for e in store.audit_logs)
    assert verify_audit_log(db=store.make_session()).valid is True


def test_e2e_exhausted_retries_creates_dead_letter_and_valid_audit_chain():
    store = _InMemoryStore()
    wf = _make_workflow(store, _build_workflow_definition(with_retries=True))
    receipt = _generate_synthetic_receipts(count=1, seed=1)[0]
    scheduled_retries: list[tuple[list, int]] = []

    class _AlwaysDownDBConnector:
        def execute(self, config, context):
            err = ConnectorError("database unavailable")
            err.__cause__ = ConnectionRefusedError("connection refused")
            raise err

    def _fake_apply_async(args, countdown):
        scheduled_retries.append((args, countdown))
        return SimpleNamespace(id=f"retry-{len(scheduled_retries)}")

    with (
        patch.object(workflow_tasks, "SessionLocal", side_effect=store.make_session),
        patch.object(workflow_tasks, "get_connector", return_value=_AlwaysDownDBConnector()),
        patch("app.routers.webhooks.process_workflow_run.delay", return_value=SimpleNamespace(id="t1")),
        patch.object(workflow_tasks.process_workflow_run, "apply_async", side_effect=_fake_apply_async),
    ):
        trig = trigger_workflow_webhook(wf.id, payload=receipt, db=store.make_session())

        res1 = workflow_tasks.process_workflow_run(str(trig.run_id), start_index=0)
        assert res1["status"] == "retrying" and res1["retry_in_seconds"] == 1

        res2 = workflow_tasks.process_workflow_run(*scheduled_retries[0][0])
        assert res2["status"] == "retrying" and res2["retry_in_seconds"] == 2

        res3 = workflow_tasks.process_workflow_run(*scheduled_retries[1][0])
        assert res3["status"] == "failed"
        assert res3["reason"] == "retries_exhausted"
        assert res3["retry_count"] == 2

    assert store.runs[trig.run_id].status == RunStatus.FAILED
    assert len(store.dead_letters) == 1
    assert store.dead_letters[0].retry_count == 2
    assert verify_audit_log(db=store.make_session()).valid is True
