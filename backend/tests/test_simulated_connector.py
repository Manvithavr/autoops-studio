import pytest

from app.connectors import (
    BaseConnector,
    ConnectorError,
    SimulatedAPIConnector,
    get_connector,
    has_connector,
)
from app.services.retries import is_temporary_error


def test_simulated_api_registered_under_common_interface():
    assert has_connector("simulated_api") is True
    assert isinstance(get_connector("simulated_api"), BaseConnector)


def test_simulated_api_fails_first_two_attempts_then_succeeds():
    connector = SimulatedAPIConnector()
    config = {"fail_attempts": 2}

    for attempt in (1, 2):
        with pytest.raises(ConnectorError) as exc_info:
            connector.execute(config, {"_attempt": attempt})
        assert is_temporary_error(exc_info.value) is True

    result = connector.execute(config, {"_attempt": 3})
    assert result["connector"] == "simulated_api"
    assert result["ok"] is True
    assert result["attempt"] == 3


def test_simulated_api_always_fail_raises_temporary_error():
    connector = SimulatedAPIConnector()
    config = {"always_fail": True, "error_message": "Simulated 503 outage"}

    for attempt in (1, 2, 3, 4):
        with pytest.raises(ConnectorError, match="Simulated 503 outage") as exc_info:
            connector.execute(config, {"_attempt": attempt})
        assert is_temporary_error(exc_info.value) is True


def test_simulated_api_validation_errors_are_permanent():
    connector = SimulatedAPIConnector()
    with pytest.raises(ConnectorError, match="boolean"):
        connector.execute({"always_fail": "yes"}, {})
    with pytest.raises(ConnectorError, match="non-negative integer"):
        connector.execute({"fail_attempts": -1}, {})
