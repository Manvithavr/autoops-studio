from abc import ABC, abstractmethod
import re
from typing import Any

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
_EXACT_PLACEHOLDER_RE = re.compile(r"^\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}$")
_MISSING = object()


class ConnectorError(RuntimeError):
    """Raised when a connector is misconfigured or fails to execute."""


def lookup_context_path(context: dict[str, Any], path: str) -> Any:
    """Safely look up a dotted path in nested dicts/lists without getattr/eval."""
    current: Any = context
    for segment in path.split("."):
        if isinstance(current, dict):
            if segment not in current:
                return _MISSING
            current = current[segment]
        elif isinstance(current, list):
            if not segment.isdigit():
                return _MISSING
            idx = int(segment)
            if idx < 0 or idx >= len(current):
                return _MISSING
            current = current[idx]
        else:
            return _MISSING
    return current


def render_template(template: str, context: dict[str, Any]) -> str:
    """Replace {{dotted.path}} placeholders in a string with values from context."""

    def _replace(match: re.Match[str]) -> str:
        value = lookup_context_path(context, match.group(1))
        if value is _MISSING or value is None:
            return ""
        return str(value)

    return _PLACEHOLDER_RE.sub(_replace, template)


def resolve_template_value(value: Any, context: dict[str, Any]) -> Any:
    """Resolve placeholders inside a parameter value, preserving types for exact matches."""
    if isinstance(value, str):
        exact = _EXACT_PLACEHOLDER_RE.match(value.strip())
        if exact:
            resolved = lookup_context_path(context, exact.group(1))
            return None if resolved is _MISSING else resolved
        return render_template(value, context)
    if isinstance(value, list):
        return [resolve_template_value(item, context) for item in value]
    if isinstance(value, dict):
        return {k: resolve_template_value(v, context) for k, v in value.items()}
    return value


class BaseConnector(ABC):
    """Common interface for workflow action connectors."""

    connector_type: str

    @abstractmethod
    def execute(self, config: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        """Execute the connector action using step config and run context."""
