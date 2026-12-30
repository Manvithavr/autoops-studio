import traceback
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.celery_app import celery_app
from app.config import settings
from app.connectors import get_connector, has_connector
from app.db import SessionLocal
from app.models.entities import (
    Approval,
    ApprovalStatus,
    DeadLetter,
    Run,
    RunStatus,
    StepRun,
    StepRunStatus,
)
from app.services.approvals import generate_approval_token
from app.services.audit import append_audit_log
from app.services.retries import (
    compute_backoff_seconds,
    is_temporary_error,
    resolve_retry_policy,
)
from app.services.rules import evaluate_and_audit_rules, evaluate_rules

TASK_NAME = "app.tasks.workflow_tasks.process_workflow_run"


@celery_app.task(name=TASK_NAME)
def process_workflow_run(run_id: str, start_index: int = 0) -> dict[str, Any]:
    run_uuid = uuid.UUID(run_id)
    current_step_run_id: uuid.UUID | None = None
    current_step_dict: dict[str, Any] | None = None
    current_step_index: int = start_index
    db = SessionLocal()

    try:
        run = db.scalars(
            select(Run)
            .options(joinedload(Run.workflow))
            .where(Run.id == run_uuid)
        ).first()
        if run is None:
            return {"run_id": run_id, "status": "not_found", "steps_executed": 0}

        if start_index > 0 and run.status in (
            RunStatus.CANCELLED,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
        ):
            return {"run_id": run_id, "status": run.status.value, "steps_executed": 0}

        existing_steps = db.scalars(
            select(StepRun)
            .where(StepRun.run_id == run.id)
            .order_by(StepRun.sequence.asc())
        ).all()
        existing_by_seq: dict[int, StepRun] = {s.sequence: s for s in existing_steps}

        now = datetime.now(timezone.utc)
        run.status = RunStatus.RUNNING
        if run.started_at is None and start_index == 0:
            run.started_at = now
            append_audit_log(
                db,
                entity_type="run",
                entity_id=run.id,
                action="run.started",
                actor="celery_worker",
                details={
                    "workflow_id": str(run.workflow_id),
                    "workflow_name": run.workflow.name,
                    "workflow_version": run.workflow.version,
                },
            )
            db.commit()
        elif start_index > 0 and start_index not in existing_by_seq:
            append_audit_log(
                db,
                entity_type="run",
                entity_id=run.id,
                action="run.resumed",
                actor="celery_worker",
                details={
                    "workflow_id": str(run.workflow_id),
                    "resume_from_step_index": start_index,
                },
            )
            db.commit()

        definition = run.workflow.definition or {}
        raw_steps = definition.get("steps", [])
        if not isinstance(raw_steps, list):
            raise ValueError("Workflow definition 'steps' must be a list.")

        current_payload = dict(run.input_payload or {})
        rule_results: list[dict[str, Any]] = []
        raw_rules = definition.get("rules")
        if raw_rules is not None:
            if not isinstance(raw_rules, list):
                raise ValueError("Workflow definition 'rules' must be a list.")
            if raw_rules:
                if start_index == 0 and not existing_by_seq:
                    rule_results = evaluate_and_audit_rules(
                        db,
                        entity_type="run",
                        entity_id=run.id,
                        rules=raw_rules,
                        data=current_payload,
                        actor="celery_worker",
                        extra_details={"scope": "workflow"},
                    )
                    db.commit()
                else:
                    rule_results = evaluate_rules(raw_rules, current_payload)

        rule_matches = {r["rule_name"]: r["matched"] for r in rule_results}
        step_results: list[dict[str, Any]] = []

        for idx, raw_step in enumerate(raw_steps):
            existing_step = existing_by_seq.get(idx)

            # Never repeat actions that already succeeded or were skipped
            if existing_step is not None:
                if existing_step.status in (
                    StepRunStatus.COMPLETED,
                    StepRunStatus.SKIPPED,
                ):
                    step_results.append(
                        existing_step.output_payload
                        if existing_step.output_payload is not None
                        else {
                            "step_key": existing_step.step_key,
                            "step_type": existing_step.step_type,
                            "status": existing_step.status.value,
                        }
                    )
                    continue
                if existing_step.status == StepRunStatus.WAITING_APPROVAL:
                    return {
                        "run_id": str(run.id),
                        "status": RunStatus.WAITING_APPROVAL.value,
                        "step_key": existing_step.step_key,
                        "steps_executed": len(step_results),
                    }

            if idx < start_index:
                continue
            if not isinstance(raw_step, dict):
                raise ValueError(f"Workflow step at index {idx} must be an object.")

            current_step_dict = raw_step
            current_step_index = idx

            step_key = str(raw_step.get("key") or f"step_{idx}")
            step_type = str(raw_step.get("type") or "task")

            referenced_rule = raw_step.get("rule")
            if referenced_rule is not None:
                rule_name = str(referenced_rule)
                if rule_name not in rule_matches:
                    raise ValueError(
                        f"Step '{step_key}' references unknown rule '{rule_name}'."
                    )
                if not rule_matches[rule_name]:
                    skipped_step = StepRun(
                        run_id=run.id,
                        step_key=step_key,
                        step_type=step_type,
                        sequence=idx,
                        status=StepRunStatus.SKIPPED,
                        attempt=1,
                        input_payload=current_payload,
                        completed_at=datetime.now(timezone.utc),
                    )
                    db.add(skipped_step)
                    db.flush()
                    append_audit_log(
                        db,
                        entity_type="step_run",
                        entity_id=skipped_step.id,
                        action="step.skipped",
                        actor="celery_worker",
                        details={
                            "run_id": str(run.id),
                            "step_key": step_key,
                            "step_type": step_type,
                            "sequence": idx,
                            "reason": "rule_not_matched",
                            "rule_name": rule_name,
                        },
                    )
                    db.commit()
                    step_results.append(
                        {
                            "step_key": step_key,
                            "step_type": step_type,
                            "processed": False,
                            "skipped": True,
                            "rule_name": rule_name,
                        }
                    )
                    continue

            step_condition = raw_step.get("condition")
            if step_condition is not None and existing_step is None:
                cond_results = evaluate_and_audit_rules(
                    db,
                    entity_type="run",
                    entity_id=run.id,
                    rules=[
                        {
                            "name": f"step.{step_key}.condition",
                            "condition": step_condition,
                        }
                    ],
                    data=current_payload,
                    actor="celery_worker",
                    extra_details={"scope": "step", "step_key": step_key},
                )
                db.commit()
                if not cond_results[0]["matched"]:
                    skipped_step = StepRun(
                        run_id=run.id,
                        step_key=step_key,
                        step_type=step_type,
                        sequence=idx,
                        status=StepRunStatus.SKIPPED,
                        attempt=1,
                        input_payload=current_payload,
                        completed_at=datetime.now(timezone.utc),
                    )
                    db.add(skipped_step)
                    db.flush()
                    append_audit_log(
                        db,
                        entity_type="step_run",
                        entity_id=skipped_step.id,
                        action="step.skipped",
                        actor="celery_worker",
                        details={
                            "run_id": str(run.id),
                            "step_key": step_key,
                            "step_type": step_type,
                            "sequence": idx,
                        },
                    )
                    db.commit()
                    step_results.append(
                        {
                            "step_key": step_key,
                            "step_type": step_type,
                            "processed": False,
                            "skipped": True,
                        }
                    )
                    continue

            if existing_step is None:
                step_run = StepRun(
                    run_id=run.id,
                    step_key=step_key,
                    step_type=step_type,
                    sequence=idx,
                    status=StepRunStatus.RUNNING,
                    attempt=1,
                    input_payload=current_payload,
                    started_at=datetime.now(timezone.utc),
                )
                db.add(step_run)
                db.flush()
            else:
                step_run = existing_step
                step_run.attempt += 1
                step_run.status = StepRunStatus.RUNNING
                step_run.error_message = None
                step_run.completed_at = None
                step_run.started_at = datetime.now(timezone.utc)
                db.flush()

            current_step_run_id = step_run.id

            append_audit_log(
                db,
                entity_type="step_run",
                entity_id=step_run.id,
                action="step.started",
                actor="celery_worker",
                details={
                    "run_id": str(run.id),
                    "step_key": step_key,
                    "step_type": step_type,
                    "sequence": idx,
                    "attempt": step_run.attempt,
                },
            )
            db.commit()

            if step_type == "approval":
                step_config = raw_step.get("config") or {}
                if not isinstance(step_config, dict):
                    raise ValueError(f"Approval step '{step_key}' config must be a JSON object.")

                recipient = step_config.get("to") or step_config.get("assigned_to")
                if not recipient:
                    raise ValueError(
                        f"Approval step '{step_key}' requires 'config.to' (or 'config.assigned_to')."
                    )

                ttl_minutes = step_config.get(
                    "expires_minutes", settings.approval_token_ttl_minutes
                )
                if (
                    not isinstance(ttl_minutes, (int, float))
                    or isinstance(ttl_minutes, bool)
                    or ttl_minutes <= 0
                ):
                    raise ValueError(
                        f"Approval step '{step_key}' 'expires_minutes' must be a positive number."
                    )

                raw_token, token_hash = generate_approval_token()
                expires_at = datetime.now(timezone.utc) + timedelta(minutes=float(ttl_minutes))
                approval_url = f"{settings.frontend_url.rstrip('/')}/approvals/{raw_token}"

                assigned_to_str = (
                    ", ".join(recipient) if isinstance(recipient, list) else str(recipient)
                )

                approval = Approval(
                    run_id=run.id,
                    step_run_id=step_run.id,
                    status=ApprovalStatus.PENDING,
                    token_hash=token_hash,
                    requested_by="celery_worker",
                    assigned_to=assigned_to_str,
                    expires_at=expires_at,
                )
                db.add(approval)
                db.flush()

                subject = step_config.get(
                    "subject", f"Approval required: {run.workflow.name} ({step_key})"
                )
                raw_body = step_config.get(
                    "body",
                    "Approval is required to continue workflow '{{workflow_name}}' "
                    "(run {{run_id}}, step '{{step_key}}').\n\n"
                    "Review and decide here:\n{{approval_url}}\n\n"
                    "This link expires at {{expires_at}} and can only be used once.",
                )
                if "{{approval_url}}" not in raw_body:
                    raw_body = f"{raw_body}\n\nReview and decide: {{{{approval_url}}}}"

                email_context = {
                    **current_payload,
                    "workflow_name": run.workflow.name,
                    "run_id": str(run.id),
                    "step_key": step_key,
                    "approval_id": str(approval.id),
                    "approval_url": approval_url,
                    "expires_at": expires_at.isoformat(),
                }
                smtp_result = get_connector("smtp").execute(
                    {
                        "to": recipient,
                        "subject": subject,
                        "body": raw_body,
                        "body_type": step_config.get("body_type", "plain"),
                    },
                    email_context,
                )

                step_run.status = StepRunStatus.WAITING_APPROVAL
                step_run.output_payload = {
                    "approval_id": str(approval.id),
                    "assigned_to": assigned_to_str,
                    "expires_at": expires_at.isoformat(),
                    "email": smtp_result,
                }
                run.status = RunStatus.WAITING_APPROVAL

                append_audit_log(
                    db,
                    entity_type="approval",
                    entity_id=approval.id,
                    action="approval.requested",
                    actor="celery_worker",
                    details={
                        "run_id": str(run.id),
                        "step_run_id": str(step_run.id),
                        "step_key": step_key,
                        "assigned_to": assigned_to_str,
                        "expires_at": expires_at.isoformat(),
                        "email_sent": smtp_result.get("sent", False),
                    },
                )
                db.commit()

                # Release the Celery worker immediately instead of waiting for human action
                return {
                    "run_id": str(run.id),
                    "status": run.status.value,
                    "approval_id": str(approval.id),
                    "step_key": step_key,
                    "steps_executed": len(step_results),
                }

            if has_connector(step_type):
                step_config = raw_step.get("config") or {}
                exec_context = (
                    {**current_payload, "_attempt": step_run.attempt}
                    if step_type == "simulated_api"
                    else current_payload
                )
                output = get_connector(step_type).execute(step_config, exec_context)
            else:
                output = {
                    "step_key": step_key,
                    "step_type": step_type,
                    "processed": True,
                    "input_keys": sorted(current_payload.keys()),
                }

            step_run.status = StepRunStatus.COMPLETED
            step_run.output_payload = output
            step_run.completed_at = datetime.now(timezone.utc)
            append_audit_log(
                db,
                entity_type="step_run",
                entity_id=step_run.id,
                action="step.completed",
                actor="celery_worker",
                details={
                    "run_id": str(run.id),
                    "step_key": step_key,
                    "step_type": step_type,
                    "sequence": idx,
                    "attempt": step_run.attempt,
                    "output": output,
                },
            )
            db.commit()

            step_results.append(output)
            current_step_run_id = None
            current_step_dict = None

        run.status = RunStatus.COMPLETED
        if start_index > 0:
            all_step_runs = db.scalars(
                select(StepRun)
                .where(StepRun.run_id == run.id)
                .order_by(StepRun.sequence.asc())
            ).all()
            final_steps = [
                s.output_payload
                if s.output_payload is not None
                else {
                    "step_key": s.step_key,
                    "step_type": s.step_type,
                    "status": s.status.value,
                }
                for s in all_step_runs
            ]
        else:
            final_steps = step_results

        output_payload: dict[str, Any] = {"steps": final_steps}
        if rule_results:
            output_payload["rules"] = [
                {"rule_name": r["rule_name"], "matched": r["matched"]}
                for r in rule_results
            ]
        run.output_payload = output_payload
        run.completed_at = datetime.now(timezone.utc)
        append_audit_log(
            db,
            entity_type="run",
            entity_id=run.id,
            action="run.completed",
            actor="celery_worker",
            details={"steps_executed": len(final_steps)},
        )
        db.commit()

        return {
            "run_id": str(run.id),
            "status": run.status.value,
            "steps_executed": len(final_steps),
        }

    except Exception as exc:
        db.rollback()
        error_text = str(exc)
        tb_text = traceback.format_exc()
        failed_at = datetime.now(timezone.utc)

        failed_step = (
            db.get(StepRun, current_step_run_id)
            if current_step_run_id is not None
            else None
        )
        failed_run = db.get(Run, run_uuid)
        retry_count = (failed_step.attempt - 1) if failed_step is not None else 0
        temporary = is_temporary_error(exc)

        try:
            max_retries, base_delay, max_delay = resolve_retry_policy(
                current_step_dict,
                default_max_retries=settings.action_max_retries,
                default_base_delay=settings.action_retry_base_delay_seconds,
                default_max_delay=settings.action_retry_max_delay_seconds,
            )
        except ValueError:
            max_retries = 0
            base_delay = settings.action_retry_base_delay_seconds
            max_delay = settings.action_retry_max_delay_seconds

        if failed_step is not None and temporary and retry_count < max_retries:
            delay_seconds = compute_backoff_seconds(
                retry_count,
                base_delay_seconds=base_delay,
                max_delay_seconds=max_delay,
            )
            failed_step.status = StepRunStatus.FAILED
            failed_step.error_message = error_text
            failed_step.completed_at = failed_at
            if failed_run is not None:
                failed_run.status = RunStatus.RUNNING
                failed_run.error_message = error_text

            append_audit_log(
                db,
                entity_type="step_run",
                entity_id=failed_step.id,
                action="step.retry_scheduled",
                actor="celery_worker",
                details={
                    "run_id": run_id,
                    "step_key": failed_step.step_key,
                    "attempt": failed_step.attempt,
                    "next_attempt": failed_step.attempt + 1,
                    "retry_count": retry_count + 1,
                    "max_retries": max_retries,
                    "delay_seconds": delay_seconds,
                    "error": error_text,
                },
            )
            db.commit()

            process_workflow_run.apply_async(
                args=[run_id, current_step_index],
                countdown=delay_seconds,
            )
            return {
                "run_id": run_id,
                "status": "retrying",
                "step_key": failed_step.step_key,
                "attempt": failed_step.attempt,
                "retry_in_seconds": delay_seconds,
            }

        reason = (
            "retries_exhausted"
            if (temporary and failed_step is not None and retry_count >= max_retries)
            else "permanent_error"
        )

        if failed_step is not None:
            failed_step.status = StepRunStatus.FAILED
            failed_step.error_message = error_text
            failed_step.completed_at = failed_at
            append_audit_log(
                db,
                entity_type="step_run",
                entity_id=failed_step.id,
                action="step.failed",
                actor="celery_worker",
                details={
                    "run_id": run_id,
                    "step_key": failed_step.step_key,
                    "attempt": failed_step.attempt,
                    "retry_count": retry_count,
                    "temporary_error": temporary,
                    "reason": reason,
                    "error": error_text,
                },
            )

        if failed_run is not None:
            failed_run.status = RunStatus.FAILED
            failed_run.error_message = error_text
            failed_run.completed_at = failed_at
            append_audit_log(
                db,
                entity_type="run",
                entity_id=failed_run.id,
                action="run.failed",
                actor="celery_worker",
                details={
                    "reason": reason,
                    "retry_count": retry_count,
                    "error": error_text,
                },
            )

        dead_letter = DeadLetter(
            run_id=failed_run.id if failed_run is not None else None,
            step_run_id=failed_step.id if failed_step is not None else None,
            task_name=TASK_NAME,
            payload={
                "run_id": run_id,
                "step_key": failed_step.step_key if failed_step is not None else None,
                "step_index": current_step_index,
                "reason": reason,
            },
            error_message=error_text,
            traceback=tb_text,
            retry_count=retry_count,
        )
        db.add(dead_letter)
        db.commit()
        return {
            "run_id": run_id,
            "status": "failed",
            "reason": reason,
            "retry_count": retry_count,
        }
    finally:
        db.close()
