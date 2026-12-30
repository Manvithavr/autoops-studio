from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Role, get_current_role, require_manager_or_admin
from app.db import get_db
from app.models.entities import DeadLetter
from app.schemas.entities import DeadLetterRead, DeadLetterResolveRequest
from app.services.audit import append_audit_log

router = APIRouter(prefix="/dead-letters", tags=["dead-letters"])


@router.get("", response_model=list[DeadLetterRead])
def list_dead_letters(
    run_id: uuid.UUID | None = Query(default=None),
    resolved: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> list[DeadLetter]:
    stmt = select(DeadLetter).order_by(DeadLetter.created_at.desc())
    if run_id is not None:
        stmt = stmt.where(DeadLetter.run_id == run_id)
    if resolved is not None:
        stmt = stmt.where(DeadLetter.resolved.is_(resolved))
    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all())


@router.post("/{dead_letter_id}/resolve", response_model=DeadLetterRead)
def resolve_dead_letter(
    dead_letter_id: uuid.UUID,
    payload: DeadLetterResolveRequest = Body(default_factory=DeadLetterResolveRequest),
    db: Session = Depends(get_db),
    role: Role = Depends(require_manager_or_admin),
) -> DeadLetter:
    entry = db.scalars(
        select(DeadLetter)
        .where(DeadLetter.id == dead_letter_id)
        .with_for_update()
    ).first()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dead letter entry not found.",
        )
    if entry.resolved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Dead letter entry is already resolved.",
        )

    now = datetime.now(timezone.utc)
    note = payload.note.strip() if payload.note and payload.note.strip() else None

    entry.resolved = True
    entry.resolved_at = now
    append_audit_log(
        db,
        entity_type="dead_letter",
        entity_id=entry.id,
        action="dead_letter.resolved",
        actor=f"{role}_key",
        details={
            "run_id": str(entry.run_id) if entry.run_id is not None else None,
            "step_run_id": str(entry.step_run_id) if entry.step_run_id is not None else None,
            "task_name": entry.task_name,
            "error_message": entry.error_message,
            "note": note,
        },
    )
    db.commit()
    db.refresh(entry)
    return entry
