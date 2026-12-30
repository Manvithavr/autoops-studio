from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Role, get_current_role, require_manager_or_admin
from app.db import get_db
from app.models.entities import Approval, ApprovalStatus, Run, RunStatus, StepRun, StepRunStatus, Workflow
from app.schemas.entities import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalDetailRead,
    ApprovalRead,
)
from app.services.approvals import hash_approval_token, is_approval_expired
from app.services.audit import append_audit_log
from app.tasks.workflow_tasks import process_workflow_run

router = APIRouter(prefix="/approvals", tags=["approvals"])


def _apply_approval_decision(
    approval: Approval,
    payload: ApprovalDecisionRequest,
    db: Session,
    *,
    default_actor: str | None = None,
) -> ApprovalDecisionResponse:
    now = datetime.now(timezone.utc)
    if approval.used_at is not None or approval.status != ApprovalStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This approval link has already been used.",
        )

    if is_approval_expired(approval.expires_at, now=now):
        approval.status = ApprovalStatus.EXPIRED
        approval.used_at = now
        append_audit_log(
            db,
            entity_type="approval",
            entity_id=approval.id,
            action="approval.expired",
            actor=default_actor or "approval_link",
            details={
                "run_id": str(approval.run_id),
                "step_run_id": str(approval.step_run_id) if approval.step_run_id else None,
                "expires_at": approval.expires_at.isoformat() if approval.expires_at else None,
            },
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This approval link has expired.",
        )

    run = db.get(Run, approval.run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Associated run not found.",
        )
    step_run = (
        db.get(StepRun, approval.step_run_id)
        if approval.step_run_id is not None
        else None
    )

    actor = payload.decided_by or default_actor or approval.assigned_to or "approver"
    approval.used_at = now
    approval.decided_at = now
    approval.decided_by = actor
    approval.decision_comment = payload.comment

    prior_output = dict(step_run.output_payload or {}) if step_run is not None else {}

    if payload.decision == "approve":
        approval.status = ApprovalStatus.APPROVED
        if step_run is not None:
            step_run.status = StepRunStatus.COMPLETED
            step_run.completed_at = now
            step_run.output_payload = {
                **prior_output,
                "decision": "approved",
                "decided_by": actor,
                "comment": payload.comment,
                "decided_at": now.isoformat(),
            }
        run.status = RunStatus.RUNNING

        append_audit_log(
            db,
            entity_type="approval",
            entity_id=approval.id,
            action="approval.approved",
            actor=actor,
            details={
                "run_id": str(run.id),
                "step_run_id": str(step_run.id) if step_run is not None else None,
                "step_key": step_run.step_key if step_run is not None else None,
                "comment": payload.comment,
            },
        )
        if step_run is not None:
            append_audit_log(
                db,
                entity_type="step_run",
                entity_id=step_run.id,
                action="step.completed",
                actor=actor,
                details={
                    "run_id": str(run.id),
                    "step_key": step_run.step_key,
                    "step_type": step_run.step_type,
                    "sequence": step_run.sequence,
                    "output": step_run.output_payload,
                },
            )
        db.commit()

        next_index = (step_run.sequence + 1) if step_run is not None else 0
        try:
            task = process_workflow_run.delay(str(run.id), start_index=next_index)
        except Exception as exc:
            run.status = RunStatus.FAILED
            run.error_message = f"Failed to resume run after approval: {exc}"
            run.completed_at = datetime.now(timezone.utc)
            append_audit_log(
                db,
                entity_type="run",
                entity_id=run.id,
                action="run.resume_failed",
                actor="system",
                details={"error": str(exc)},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Approval recorded, but failed to enqueue resumed run.",
            ) from exc

        return ApprovalDecisionResponse(
            approval_id=approval.id,
            run_id=run.id,
            approval_status=approval.status,
            run_status=run.status,
            resumed_task_id=task.id,
        )

    # payload.decision == "reject"
    approval.status = ApprovalStatus.REJECTED
    if step_run is not None:
        step_run.status = StepRunStatus.COMPLETED
        step_run.completed_at = now
        step_run.output_payload = {
            **prior_output,
            "decision": "rejected",
            "decided_by": actor,
            "comment": payload.comment,
            "decided_at": now.isoformat(),
        }
    run.status = RunStatus.CANCELLED
    rejection_label = (
        f"Rejected at step '{step_run.step_key}'"
        if step_run is not None
        else "Rejected during approval"
    )
    run.error_message = (
        f"{rejection_label}: {payload.comment}" if payload.comment else rejection_label
    )
    run.completed_at = now

    append_audit_log(
        db,
        entity_type="approval",
        entity_id=approval.id,
        action="approval.rejected",
        actor=actor,
        details={
            "run_id": str(run.id),
            "step_run_id": str(step_run.id) if step_run is not None else None,
            "step_key": step_run.step_key if step_run is not None else None,
            "comment": payload.comment,
        },
    )
    append_audit_log(
        db,
        entity_type="run",
        entity_id=run.id,
        action="run.cancelled",
        actor=actor,
        details={
            "reason": "approval_rejected",
            "approval_id": str(approval.id),
            "comment": payload.comment,
        },
    )
    db.commit()

    return ApprovalDecisionResponse(
        approval_id=approval.id,
        run_id=run.id,
        approval_status=approval.status,
        run_status=run.status,
        resumed_task_id=None,
    )


@router.get("", response_model=list[ApprovalRead])
def list_approvals(
    approval_status: ApprovalStatus | None = Query(default=None, alias="status"),
    run_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> list[Approval]:
    stmt = select(Approval).order_by(Approval.created_at.desc())
    if approval_status is not None:
        stmt = stmt.where(Approval.status == approval_status)
    if run_id is not None:
        stmt = stmt.where(Approval.run_id == run_id)
    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all())


@router.post("/id/{approval_id}/decision", response_model=ApprovalDecisionResponse)
def submit_approval_decision_by_id(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    db: Session = Depends(get_db),
    role: Role = Depends(require_manager_or_admin),
) -> ApprovalDecisionResponse:
    """Approve or reject from the Pending Approvals UI (requires manager or admin key)."""
    approval = db.scalars(
        select(Approval)
        .where(Approval.id == approval_id)
        .with_for_update()
    ).first()
    if approval is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval not found.",
        )
    return _apply_approval_decision(
        approval,
        payload,
        db,
        default_actor=f"{role}_key",
    )


@router.get("/{token}", response_model=ApprovalDetailRead)
def get_approval_by_token(
    token: str,
    db: Session = Depends(get_db),
) -> ApprovalDetailRead:
    token_hash = hash_approval_token(token)
    approval = db.scalars(
        select(Approval).where(Approval.token_hash == token_hash)
    ).first()
    if approval is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval link not found.",
        )

    run = db.get(Run, approval.run_id)
    workflow = db.get(Workflow, run.workflow_id) if run is not None else None
    step_run = (
        db.get(StepRun, approval.step_run_id)
        if approval.step_run_id is not None
        else None
    )

    already_used = (
        approval.used_at is not None or approval.status != ApprovalStatus.PENDING
    )
    expired = (not already_used) and is_approval_expired(approval.expires_at)
    effective_status = ApprovalStatus.EXPIRED if expired else approval.status

    return ApprovalDetailRead(
        approval_id=approval.id,
        run_id=approval.run_id,
        workflow_name=workflow.name if workflow is not None else "unknown",
        step_key=step_run.step_key if step_run is not None else None,
        status=effective_status,
        assigned_to=approval.assigned_to,
        expires_at=approval.expires_at,
        decided_at=approval.decided_at,
        decided_by=approval.decided_by,
        decision_comment=approval.decision_comment,
        can_decide=(not already_used and not expired),
        expired=expired or approval.status == ApprovalStatus.EXPIRED,
        already_used=already_used,
        run_input_payload=dict(run.input_payload or {}) if run is not None else {},
    )


@router.post("/{token}/decision", response_model=ApprovalDecisionResponse)
def submit_approval_decision(
    token: str,
    payload: ApprovalDecisionRequest,
    db: Session = Depends(get_db),
) -> ApprovalDecisionResponse:
    token_hash = hash_approval_token(token)

    # Lock only the approvals row (PostgreSQL forbids FOR UPDATE on outer joins)
    approval = db.scalars(
        select(Approval)
        .where(Approval.token_hash == token_hash)
        .with_for_update()
    ).first()
    if approval is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval link not found.",
        )

    return _apply_approval_decision(approval, payload, db)
