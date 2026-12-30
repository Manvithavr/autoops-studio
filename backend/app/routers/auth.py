from fastapi import APIRouter, Depends

from app.auth import Role, get_current_role

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
def get_me(role: Role = Depends(get_current_role)) -> dict[str, str]:
    return {"role": role}
