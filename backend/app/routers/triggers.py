from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.services.imap_trigger import poll_imap_once

router = APIRouter(prefix="/triggers", tags=["triggers"])


@router.post("/imap/poll")
def trigger_imap_poll() -> dict[str, Any]:
    try:
        return poll_imap_once()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"IMAP poll failed: {exc}",
        ) from exc
