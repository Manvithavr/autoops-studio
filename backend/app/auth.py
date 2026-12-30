import secrets
from typing import Literal

from fastapi import Depends, Header, HTTPException, status

from app.config import settings

Role = Literal["admin", "manager"]


def resolve_role_from_key(api_key: str | None) -> Role:
    """Validate X-API-Key in constant time and return the matching role."""
    admin_key = settings.admin_api_key
    manager_key = settings.manager_api_key

    if not admin_key and not manager_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API keys are not configured on the server. Set ADMIN_API_KEY and MANAGER_API_KEY in .env.",
        )

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header.",
        )

    if admin_key and secrets.compare_digest(api_key, admin_key):
        return "admin"
    if manager_key and secrets.compare_digest(api_key, manager_key):
        return "manager"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid access key.",
    )


def get_current_role(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> Role:
    return resolve_role_from_key(x_api_key)


def require_admin(role: Role = Depends(get_current_role)) -> Role:
    if role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access key is required for this action.",
        )
    return role


def require_manager_or_admin(role: Role = Depends(get_current_role)) -> Role:
    if role not in ("admin", "manager"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manager or admin access key is required for this action.",
        )
    return role
