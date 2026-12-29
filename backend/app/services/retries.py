import errno
import smtplib
import socket
from typing import Any

# PostgreSQL SQLSTATE codes that are commonly transient / retryable
_TRANSIENT_PGCODES = frozenset(
    {
        "08000",  # connection_exception
        "08003",  # connection_does_not_exist
        "08006",  # connection_failure
        "40001",  # serialization_failure
        "40P01",  # deadlock_detected
        "53300",  # too_many_connections
        "57P03",  # cannot_connect_now
    }
)

_TRANSIENT_ERRNOS = frozenset(
    {
        errno.ECONNABORTED,
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
        errno.ETIMEDOUT,
    }
)

_TRANSIENT_DB_CLASS_NAMES = frozenset(
    {
        "OperationalError",
        "DisconnectionError",
        "InterfaceError",
        "SerializationFailure",
        "DeadlockDetected",
        "QueryCanceled",
    }
)


def _unwrap_exception(exc: BaseException) -> BaseException:
    """Unwrap ConnectorError-style chained causes to inspect the root error."""
    seen: set[int] = set()
    current: BaseException = exc
    while current.__cause__ is not None and id(current) not in seen:
        seen.add(id(current))
        if current.__class__.__name__ == "ConnectorError":
            current = current.__cause__
        else:
            break
    return current


def is_temporary_error(exc: BaseException) -> bool:
    """Return True if exc represents a transient error worth retrying."""
    root = _unwrap_exception(exc)

    # Explicit SMTP response codes: 4xx are temporary, 5xx are permanent
    if isinstance(root, smtplib.SMTPResponseException):
        return 400 <= int(root.smtp_code) < 500
    if isinstance(root, (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError)):
        return True

    # Standard network / timeout errors
    if isinstance(root, (TimeoutError, ConnectionError, socket.timeout, socket.gaierror)):
        return True
    if isinstance(root, OSError) and root.errno in _TRANSIENT_ERRNOS:
        return True

    # Google API / HTTP-style transient status codes (429 rate limit, 5xx)
    resp = getattr(root, "resp", None)
    http_status = getattr(resp, "status", None)
    if isinstance(http_status, int) and (http_status == 429 or 500 <= http_status < 600):
        return True

    # Check DBAPI/SQLAlchemy transient errors without hard-importing optional libs
    orig = getattr(root, "orig", None)
    pgcode = getattr(orig, "pgcode", None) or getattr(root, "pgcode", None)
    if isinstance(pgcode, str):
        if pgcode in _TRANSIENT_PGCODES:
            return True
        # Known non-transient SQLSTATE classes (syntax, integrity, auth)
        if pgcode[:2] in {"22", "23", "28", "42"}:
            return False

    class_name = root.__class__.__name__
    orig_class_name = orig.__class__.__name__ if orig is not None else ""
    if class_name in _TRANSIENT_DB_CLASS_NAMES or orig_class_name in _TRANSIENT_DB_CLASS_NAMES:
        return True

    return False


def compute_backoff_seconds(
    retry_number: int,
    *,
    base_delay_seconds: int = 2,
    max_delay_seconds: int = 60,
) -> int:
    """Return deterministic exponential backoff delay in seconds.

    retry_number=0 -> base_delay, retry_number=1 -> base_delay*2, ...
    """
    if retry_number < 0:
        retry_number = 0
    delay = base_delay_seconds * (2 ** retry_number)
    return int(min(delay, max_delay_seconds))


def resolve_retry_policy(
    raw_step: dict[str, Any] | None,
    *,
    default_max_retries: int,
    default_base_delay: int,
    default_max_delay: int,
) -> tuple[int, int, int]:
    """Read optional per-step retry overrides with safe validation."""
    cfg = (raw_step or {}).get("retry")
    if cfg is None:
        return default_max_retries, default_base_delay, default_max_delay
    if not isinstance(cfg, dict):
        raise ValueError("Step 'retry' config must be a JSON object.")

    max_retries = cfg.get("max_retries", default_max_retries)
    base_delay = cfg.get("base_delay_seconds", default_base_delay)
    max_delay = cfg.get("max_delay_seconds", default_max_delay)

    if not isinstance(max_retries, int) or isinstance(max_retries, bool) or max_retries < 0:
        raise ValueError("Step 'retry.max_retries' must be a non-negative integer.")
    if not isinstance(base_delay, int) or isinstance(base_delay, bool) or base_delay < 0:
        raise ValueError("Step 'retry.base_delay_seconds' must be a non-negative integer.")
    if not isinstance(max_delay, int) or isinstance(max_delay, bool) or max_delay < 0:
        raise ValueError("Step 'retry.max_delay_seconds' must be a non-negative integer.")

    return max_retries, base_delay, max_delay
