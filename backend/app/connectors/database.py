from datetime import date, datetime
from decimal import Decimal
import uuid
from typing import Any

from app.connectors.base import BaseConnector, ConnectorError, resolve_template_value

_ENGINE_CACHE: dict[str, Any] = {}


def _serialize_value(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _serialize_value(v) for k, v in value.items()}
    return value


def _get_engine(database_url: str | None = None) -> Any:
    from sqlalchemy import create_engine

    from app.config import settings
    from app.db import engine as app_engine

    target_url = database_url if database_url is not None else settings.connector_database_url
    if not target_url or target_url == settings.database_url:
        return app_engine

    cached = _ENGINE_CACHE.get(target_url)
    if cached is not None:
        return cached

    new_engine = create_engine(target_url, pool_pre_ping=True)
    _ENGINE_CACHE[target_url] = new_engine
    return new_engine


class DatabaseConnector(BaseConnector):
    """Executes parameterized SQL queries against the configured database."""

    connector_type = "database"

    def __init__(self, *, engine: Any | None = None, database_url: str | None = None) -> None:
        self._engine = engine
        self._database_url = database_url

    def execute(self, config: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(config, dict):
            raise ConnectorError("Database action config must be a JSON object.")

        query = config.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ConnectorError("Database action requires a non-empty string 'query'.")

        raw_params = config.get("params") or {}
        if not isinstance(raw_params, dict):
            raise ConnectorError("Database action 'params' must be a JSON object.")

        max_rows = config.get("max_rows", 100)
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or not (1 <= max_rows <= 1000):
            raise ConnectorError("Database action 'max_rows' must be an integer between 1 and 1000.")

        resolved_params = {
            key: resolve_template_value(val, context) for key, val in raw_params.items()
        }

        from sqlalchemy import text

        engine = self._engine if self._engine is not None else _get_engine(self._database_url)

        try:
            with engine.begin() as conn:
                result = conn.execute(text(query), resolved_params)
                if result.returns_rows:
                    fetched = result.mappings().fetchmany(max_rows)
                    rows = [
                        {col: _serialize_value(val) for col, val in dict(row).items()}
                        for row in fetched
                    ]
                    return {
                        "connector": self.connector_type,
                        "row_count": len(rows),
                        "rows": rows,
                    }
                return {
                    "connector": self.connector_type,
                    "rowcount": result.rowcount,
                }
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(f"Database action failed: {exc.__class__.__name__}: {exc}") from exc
