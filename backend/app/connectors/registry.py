from collections.abc import Callable

from app.connectors.base import BaseConnector, ConnectorError
from app.connectors.database import DatabaseConnector
from app.connectors.google_sheets import GoogleSheetsConnector
from app.connectors.simulated import SimulatedAPIConnector
from app.connectors.smtp import SMTPConnector

CONNECTOR_REGISTRY: dict[str, Callable[[], BaseConnector]] = {
    DatabaseConnector.connector_type: DatabaseConnector,
    SMTPConnector.connector_type: SMTPConnector,
    GoogleSheetsConnector.connector_type: GoogleSheetsConnector,
    SimulatedAPIConnector.connector_type: SimulatedAPIConnector,
}


def has_connector(connector_type: str) -> bool:
    return connector_type in CONNECTOR_REGISTRY


def get_connector(connector_type: str) -> BaseConnector:
    factory = CONNECTOR_REGISTRY.get(connector_type)
    if factory is None:
        raise ConnectorError(f"Unknown connector type: {connector_type!r}.")
    return factory()
