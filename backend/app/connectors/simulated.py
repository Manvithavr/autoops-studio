from typing import Any

from app.connectors.base import BaseConnector, ConnectorError


class SimulatedAPIConnector(BaseConnector):
    """Test connector that simulates temporary API failures driven by step attempt number."""

    connector_type = "simulated_api"

    def execute(self, config: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(config, dict):
            raise ConnectorError("Simulated API config must be a JSON object.")

        attempt = context.get("_attempt", 1)
        if not isinstance(attempt, int) or attempt < 1:
            attempt = 1

        always_fail = config.get("always_fail", False)
        if not isinstance(always_fail, bool):
            raise ConnectorError("Simulated API 'always_fail' must be a boolean.")

        fail_attempts = config.get("fail_attempts", 0)
        if not isinstance(fail_attempts, int) or isinstance(fail_attempts, bool) or fail_attempts < 0:
            raise ConnectorError("Simulated API 'fail_attempts' must be a non-negative integer.")

        error_message = str(
            config.get("error_message")
            or f"Simulated temporary API timeout on attempt {attempt}."
        )

        if always_fail or attempt <= fail_attempts:
            # Wrap TimeoutError so the retry engine classifies it as temporary
            raise ConnectorError(error_message) from TimeoutError(error_message)

        return {
            "connector": self.connector_type,
            "ok": True,
            "attempt": attempt,
            "message": f"Succeeded on attempt {attempt}.",
        }
