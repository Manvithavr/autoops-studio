import json
from pathlib import Path
from typing import Any

from app.connectors.base import (
    BaseConnector,
    ConnectorError,
    render_template,
    resolve_template_value,
)

SHEETS_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _normalize_values(raw_values: Any, context: dict[str, Any]) -> list[list[Any]]:
    if not isinstance(raw_values, list) or not raw_values:
        raise ConnectorError("Google Sheets action requires a non-empty list 'values'.")

    if all(isinstance(row, list) for row in raw_values):
        return [
            [resolve_template_value(cell, context) for cell in row]
            for row in raw_values
        ]
    return [[resolve_template_value(cell, context) for cell in raw_values]]


class GoogleSheetsConnector(BaseConnector):
    """Reads, appends, or updates rows in Google Sheets using a service account."""

    connector_type = "google_sheets"

    def __init__(
        self,
        *,
        service: Any | None = None,
        credentials_file: str | None = None,
        credentials_json: str | None = None,
    ) -> None:
        self._service = service
        self._credentials_file = credentials_file
        self._credentials_json = credentials_json

    def _build_service(self) -> Any:
        if self._service is not None:
            return self._service

        from google.oauth2 import service_account  # type: ignore[import-not-found]
        from googleapiclient.discovery import build  # type: ignore[import-not-found]

        from app.config import settings

        key_file = (
            self._credentials_file
            if self._credentials_file is not None
            else settings.google_service_account_file
        )
        key_json = (
            self._credentials_json
            if self._credentials_json is not None
            else settings.google_service_account_json
        )

        if key_file:
            path = Path(key_file)
            if not path.is_file():
                raise ConnectorError(
                    f"GOOGLE_SERVICE_ACCOUNT_FILE does not exist: {key_file}"
                )
            creds = service_account.Credentials.from_service_account_file(
                str(path), scopes=SHEETS_SCOPES
            )
        elif key_json:
            try:
                info = json.loads(key_json)
            except json.JSONDecodeError as exc:
                raise ConnectorError(
                    "GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON."
                ) from exc
            creds = service_account.Credentials.from_service_account_info(
                info, scopes=SHEETS_SCOPES
            )
        else:
            raise ConnectorError(
                "Google Sheets credentials are not configured "
                "(set GOOGLE_SERVICE_ACCOUNT_FILE or GOOGLE_SERVICE_ACCOUNT_JSON in .env)."
            )

        return build("sheets", "v4", credentials=creds, cache_discovery=False)

    def execute(self, config: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(config, dict):
            raise ConnectorError("Google Sheets action config must be a JSON object.")

        operation = str(config.get("operation", "append")).lower()
        if operation not in {"append", "read", "update"}:
            raise ConnectorError(
                "Google Sheets 'operation' must be 'append', 'read', or 'update'."
            )

        raw_spreadsheet_id = config.get("spreadsheet_id")
        if not isinstance(raw_spreadsheet_id, str) or not raw_spreadsheet_id.strip():
            raise ConnectorError(
                "Google Sheets action requires a non-empty string 'spreadsheet_id'."
            )
        spreadsheet_id = render_template(raw_spreadsheet_id, context).strip()
        if not spreadsheet_id:
            raise ConnectorError("Rendered 'spreadsheet_id' cannot be empty.")

        raw_range = config.get("range")
        if not isinstance(raw_range, str) or not raw_range.strip():
            raise ConnectorError(
                "Google Sheets action requires a non-empty string 'range'."
            )
        sheet_range = render_template(raw_range, context).strip()
        if not sheet_range:
            raise ConnectorError("Rendered 'range' cannot be empty.")

        value_input_option = config.get("value_input_option", "USER_ENTERED")
        if value_input_option not in {"USER_ENTERED", "RAW"}:
            raise ConnectorError(
                "Google Sheets 'value_input_option' must be 'USER_ENTERED' or 'RAW'."
            )

        try:
            service = self._build_service()
            values_api = service.spreadsheets().values()

            if operation == "read":
                response = values_api.get(
                    spreadsheetId=spreadsheet_id,
                    range=sheet_range,
                ).execute()
                rows = response.get("values", [])
                return {
                    "connector": self.connector_type,
                    "operation": operation,
                    "spreadsheet_id": spreadsheet_id,
                    "range": response.get("range", sheet_range),
                    "row_count": len(rows),
                    "values": rows,
                }

            rows = _normalize_values(config.get("values"), context)
            body = {"values": rows}

            if operation == "append":
                response = values_api.append(
                    spreadsheetId=spreadsheet_id,
                    range=sheet_range,
                    valueInputOption=value_input_option,
                    insertDataOption="INSERT_ROWS",
                    body=body,
                ).execute()
                updates = response.get("updates", {})
                return {
                    "connector": self.connector_type,
                    "operation": operation,
                    "spreadsheet_id": spreadsheet_id,
                    "range": sheet_range,
                    "updated_range": updates.get("updatedRange"),
                    "updated_rows": updates.get("updatedRows", 0),
                }

            response = values_api.update(
                spreadsheetId=spreadsheet_id,
                range=sheet_range,
                valueInputOption=value_input_option,
                body=body,
            ).execute()
            return {
                "connector": self.connector_type,
                "operation": operation,
                "spreadsheet_id": spreadsheet_id,
                "range": sheet_range,
                "updated_range": response.get("updatedRange"),
                "updated_rows": response.get("updatedRows", 0),
            }
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(
                f"Google Sheets action failed: {exc.__class__.__name__}: {exc}"
            ) from exc
