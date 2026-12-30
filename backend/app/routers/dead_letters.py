import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Role, get_current_role
from app.db import get_db
from app.models.entities import DeadLetter
from app.schemas.entities import DeadLetterRead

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
