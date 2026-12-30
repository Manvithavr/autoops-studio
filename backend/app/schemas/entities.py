import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.entities import ApprovalStatus, RunStatus, StepRunStatus


class WorkflowCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    version: int = Field(default=1, ge=1)
    definition: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class WorkflowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    version: int
    definition: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RunCreate(BaseModel):
    workflow_id: uuid.UUID
    trigger_type: str = Field(default="manual", min_length=1, max_length=64)
    input_payload: dict[str, Any] = Field(default_factory=dict)


class RunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: uuid.UUID
    status: RunStatus
    trigger_type: str
    input_payload: dict[str, Any]
    output_payload: dict[str, Any] | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class StepRunCreate(BaseModel):
    run_id: uuid.UUID
    step_key: str = Field(..., min_length=1, max_length=255)
    step_type: str = Field(..., min_length=1, max_length=64)
    sequence: int = Field(default=0, ge=0)
    input_payload: dict[str, Any] = Field(default_factory=dict)


class StepRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    step_key: str
    step_type: str
    sequence: int
    status: StepRunStatus
    attempt: int
    input_payload: dict[str, Any]
    output_payload: dict[str, Any] | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ApprovalCreate(BaseModel):
    run_id: uuid.UUID
    step_run_id: uuid.UUID | None = None
    requested_by: str | None = Field(default=None, max_length=255)
    assigned_to: str | None = Field(default=None, max_length=255)
    expires_at: datetime | None = None


class ApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    step_run_id: uuid.UUID | None
    status: ApprovalStatus
    used_at: datetime | None = None
    requested_by: str | None
    assigned_to: str | None
    decided_by: str | None
    decision_comment: str | None
    decided_at: datetime | None
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ApprovalDetailRead(BaseModel):
    approval_id: uuid.UUID
    run_id: uuid.UUID
    workflow_name: str
    step_key: str | None
    status: ApprovalStatus
    assigned_to: str | None
    expires_at: datetime | None
    decided_at: datetime | None
    decided_by: str | None
    decision_comment: str | None
    can_decide: bool
    expired: bool
    already_used: bool
    run_input_payload: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(approve|reject)$")
    decided_by: str | None = Field(default=None, max_length=255)
    comment: str | None = Field(default=None, max_length=2000)


class ApprovalDecisionResponse(BaseModel):
    approval_id: uuid.UUID
    run_id: uuid.UUID
    approval_status: ApprovalStatus
    run_status: RunStatus
    resumed_task_id: str | None = None


class AuditLogCreate(BaseModel):
    entity_type: str = Field(..., min_length=1, max_length=64)
    entity_id: uuid.UUID | None = None
    action: str = Field(..., min_length=1, max_length=128)
    actor: str | None = Field(default=None, max_length=255)
    details: dict[str, Any] = Field(default_factory=dict)


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sequence: int
    prev_hash: str
    entry_hash: str
    entity_type: str
    entity_id: uuid.UUID | None
    action: str
    actor: str | None
    details: dict[str, Any]
    created_at: datetime


class AuditVerificationResult(BaseModel):
    valid: bool
    checked_entries: int
    total_entries: int = 0
    broken_at_sequence: int | None = None
    broken_at_id: uuid.UUID | None = None
    expected_hash: str | None = None
    actual_hash: str | None = None
    reason: str | None = None


class WebhookTriggerResponse(BaseModel):
    run_id: uuid.UUID
    workflow_id: uuid.UUID
    status: RunStatus
    task_id: str


class RunDetailRead(RunRead):
    step_runs: list[StepRunRead] = Field(default_factory=list)


class DeadLetterCreate(BaseModel):
    run_id: uuid.UUID | None = None
    step_run_id: uuid.UUID | None = None
    task_name: str = Field(..., min_length=1, max_length=255)
    payload: dict[str, Any] = Field(default_factory=dict)
    error_message: str = Field(..., min_length=1)
    traceback: str | None = None
    retry_count: int = Field(default=0, ge=0)


class DeadLetterResolveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class DeadLetterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID | None
    step_run_id: uuid.UUID | None
    task_name: str
    payload: dict[str, Any]
    error_message: str
    traceback: str | None
    retry_count: int
    resolved: bool
    resolved_at: datetime | None
    created_at: datetime
