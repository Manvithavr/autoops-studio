import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Role, get_current_role
from app.db import get_db
from app.models.entities import AuditLog
from app.schemas.entities import AuditLogRead, AuditVerificationResult
from app.services.audit import verify_audit_chain

router = APIRouter(prefix="/audit-log", tags=["audit-log"])


@router.get("", response_model=list[AuditLogRead])
def list_audit_log(
    entity_type: str | None = Query(default=None),
    entity_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(AuditLog.sequence.asc())
    if entity_type is not None:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all())


@router.get("/verify", response_model=AuditVerificationResult)
def verify_audit_log(
    db: Session = Depends(get_db),
    _role: Role = Depends(get_current_role),
) -> AuditVerificationResult:
    return verify_audit_chain(db)
