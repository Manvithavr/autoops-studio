import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import Role, get_current_role
from app.db import get_db
from app.models.entities import Run, RunStatus
from app.schemas.entities import RunDetailRead, RunRead

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("", response_model=list[RunRead])
def list_runs(
    workflow_id: uuid.UUID | None = Query(default=None),
    run_status: RunStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> list[Run]:
    stmt = select(Run).order_by(Run.created_at.desc())
    if workflow_id is not None:
        stmt = stmt.where(Run.workflow_id == workflow_id)
    if run_status is not None:
        stmt = stmt.where(Run.status == run_status)
    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all())


@router.get("/{run_id}", response_model=RunDetailRead)
def get_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> Run:
    stmt = (
        select(Run)
        .options(selectinload(Run.step_runs))
        .where(Run.id == run_id)
    )
    run = db.scalars(stmt).first()
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found.",
        )
    run.step_runs.sort(key=lambda step: step.sequence)
    return run
