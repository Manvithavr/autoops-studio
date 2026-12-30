from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import Role, get_current_role, require_admin
from app.db import get_db
from app.models.entities import Workflow
from app.schemas.entities import WorkflowCreate, WorkflowRead

router = APIRouter(prefix="/workflows", tags=["workflows"])


@router.post("", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
def create_workflow(
    payload: WorkflowCreate,
    db: Session = Depends(get_db),
    _role: Role = Depends(require_admin),
) -> Workflow:
    workflow = Workflow(
        name=payload.name,
        description=payload.description,
        version=payload.version,
        definition=payload.definition,
        is_active=payload.is_active,
    )
    db.add(workflow)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A workflow with this name and version already exists.",
        ) from exc
    db.refresh(workflow)
    return workflow


@router.get("", response_model=list[WorkflowRead])
def list_workflows(
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> list[Workflow]:
    stmt = select(Workflow).order_by(Workflow.created_at.desc())
    if is_active is not None:
        stmt = stmt.where(Workflow.is_active.is_(is_active))
    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all())
