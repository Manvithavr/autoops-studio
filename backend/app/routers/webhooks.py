import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.entities import Run, RunStatus, Workflow
from app.schemas.entities import WebhookTriggerResponse
from app.services.audit import append_audit_log
from app.tasks.workflow_tasks import process_workflow_run

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post(
    "/{workflow_id}",
    response_model=WebhookTriggerResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_workflow_webhook(
    workflow_id: uuid.UUID,
    payload: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> WebhookTriggerResponse:
    workflow = db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found.",
        )
    if not workflow.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workflow is not active.",
        )

    run = Run(
        workflow_id=workflow.id,
        status=RunStatus.PENDING,
        trigger_type="webhook",
        input_payload=payload,
    )
    db.add(run)
    db.flush()

    append_audit_log(
        db,
        entity_type="run",
        entity_id=run.id,
        action="run.triggered",
        actor="webhook",
        details={
            "workflow_id": str(workflow.id),
            "workflow_name": workflow.name,
            "workflow_version": workflow.version,
        },
    )
    db.commit()
    db.refresh(run)

    try:
        task = process_workflow_run.delay(str(run.id))
    except Exception as exc:
        run.status = RunStatus.FAILED
        run.error_message = f"Failed to enqueue task: {exc}"
        run.completed_at = datetime.now(timezone.utc)
        append_audit_log(
            db,
            entity_type="run",
            entity_id=run.id,
            action="run.enqueue_failed",
            actor="webhook",
            details={"error": str(exc)},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Run created but failed to enqueue Celery task.",
        ) from exc

    return WebhookTriggerResponse(
        run_id=run.id,
        workflow_id=workflow.id,
        status=run.status,
        task_id=task.id,
    )
