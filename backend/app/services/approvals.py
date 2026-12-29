from datetime import datetime, timezone
import hashlib
import secrets


def hash_approval_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an approval token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_approval_token() -> tuple[str, str]:
    """Generate a cryptographically random URL-safe token and its SHA-256 hash."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_approval_token(raw_token)


def is_approval_expired(
    expires_at: datetime | None,
    *,
    now: datetime | None = None,
) -> bool:
    if expires_at is None:
        return False
    check_time = now if now is not None else datetime.now(timezone.utc)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return check_time >= expires_at
