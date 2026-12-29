from datetime import datetime, timezone
from decimal import Decimal
import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.connectors import (
    BaseConnector,
    ConnectorError,
    DatabaseConnector,
    SMTPConnector,
    get_connector,
    has_connector,
    render_template,
    resolve_template_value,
)


def test_registry_returns_connectors_implementing_common_interface():
    assert has_connector("database") is True
    assert has_connector("smtp") is True
    assert has_connector("unknown") is False

    assert isinstance(get_connector("database"), BaseConnector)
    assert isinstance(get_connector("smtp"), BaseConnector)

    with pytest.raises(ConnectorError, match="Unknown connector type"):
        get_connector("unknown")


def test_template_rendering_and_type_preservation():
    ctx = {
        "order_id": "ORD-42",
        "amount": 1500,
        "customer": {"email": "alice@example.com", "name": "Alice"},
        "items": [{"sku": "SKU-1"}],
    }
    assert render_template("Order {{order_id}} for {{customer.name}}", ctx) == "Order ORD-42 for Alice"
    assert render_template("Missing: {{nope.here}}", ctx) == "Missing: "
    assert resolve_template_value("{{amount}}", ctx) == 1500
    assert resolve_template_value("{{items.0.sku}}", ctx) == "SKU-1"
    assert resolve_template_value("{{missing}}", ctx) is None
    assert resolve_template_value("ID={{order_id}}", ctx) == "ID=ORD-42"


class _FakeMappings:
    def __init__(self, rows):
        self._rows = rows

    def fetchmany(self, n):
        return self._rows[:n]


class _FakeResult:
    def __init__(self, *, returns_rows, rows=None, rowcount=0):
        self.returns_rows = returns_rows
        self._rows = rows or []
        self.rowcount = rowcount

    def mappings(self):
        return _FakeMappings(self._rows)


class _FakeConnection:
    def __init__(self, result):
        self._result = result
        self.last_statement = None
        self.last_params = None

    def execute(self, statement, params):
        self.last_statement = statement
        self.last_params = params
        return self._result


class _FakeEngine:
    def __init__(self, result):
        self.conn = _FakeConnection(result)

    def begin(self):
        cm = MagicMock()
        cm.__enter__.return_value = self.conn
        cm.__exit__.return_value = False
        return cm


def test_database_connector_select_serializes_rows():
    row_id = uuid.uuid4()
    ts = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    fake_engine = _FakeEngine(
        _FakeResult(
            returns_rows=True,
            rows=[{"id": row_id, "amount": Decimal("99.50"), "created_at": ts}],
        )
    )
    connector = DatabaseConnector(engine=fake_engine)

    result = connector.execute(
        config={
            "query": "SELECT id, amount, created_at FROM workflows WHERE amount >= :min_amount",
            "params": {"min_amount": "{{amount}}"},
        },
        context={"amount": 50},
    )

    assert fake_engine.conn.last_params == {"min_amount": 50}
    assert result["connector"] == "database"
    assert result["row_count"] == 1
    assert result["rows"][0] == {
        "id": str(row_id),
        "amount": 99.5,
        "created_at": ts.isoformat(),
    }


def test_database_connector_write_returns_rowcount():
    fake_engine = _FakeEngine(_FakeResult(returns_rows=False, rowcount=2))
    connector = DatabaseConnector(engine=fake_engine)

    result = connector.execute(
        config={
            "query": "UPDATE workflows SET is_active = :active WHERE name = :name",
            "params": {"active": False, "name": "{{wf_name}}"},
        },
        context={"wf_name": "demo"},
    )

    assert fake_engine.conn.last_params == {"active": False, "name": "demo"}
    assert result == {"connector": "database", "rowcount": 2}


def test_database_connector_validation():
    connector = DatabaseConnector(engine=_FakeEngine(_FakeResult(returns_rows=False)))
    with pytest.raises(ConnectorError, match="non-empty string 'query'"):
        connector.execute({"query": "   "}, {})
    with pytest.raises(ConnectorError, match="'params' must be a JSON object"):
        connector.execute({"query": "SELECT 1", "params": ["bad"]}, {})
    with pytest.raises(ConnectorError, match="'max_rows'"):
        connector.execute({"query": "SELECT 1", "max_rows": 0}, {})


def test_smtp_connector_starttls_with_auth():
    connector = SMTPConnector(
        host="smtp.example.com",
        port=587,
        username="user@example.com",
        password="secret-password",
        from_email="noreply@example.com",
        use_tls=True,
        use_ssl=False,
        timeout=5,
    )

    mock_server = MagicMock()
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_server
    mock_cm.__exit__.return_value = False

    with patch("app.connectors.smtp.smtplib.SMTP", return_value=mock_cm) as smtp_cls:
        result = connector.execute(
            config={
                "to": "{{customer.email}}",
                "subject": "Order {{order_id}} approved",
                "body": "Amount: {{amount}}",
            },
            context={"order_id": "ORD-9", "amount": 1500, "customer": {"email": "bob@example.com"}},
        )

    smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=5)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("user@example.com", "secret-password")
    mock_server.send_message.assert_called_once()
    sent_msg = mock_server.send_message.call_args.args[0]
    assert sent_msg["To"] == "bob@example.com"
    assert sent_msg["Subject"] == "Order ORD-9 approved"
    assert result["connector"] == "smtp"
    assert result["sent"] is True
    assert "secret-password" not in str(result)


def test_smtp_connector_ssl_without_auth():
    connector = SMTPConnector(
        host="mail.example.com",
        port=465,
        username="",
        password="",
        from_email="noreply@example.com",
        use_tls=False,
        use_ssl=True,
        timeout=5,
    )

    mock_server = MagicMock()
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_server
    mock_cm.__exit__.return_value = False

    with patch("app.connectors.smtp.smtplib.SMTP_SSL", return_value=mock_cm) as ssl_cls:
        result = connector.execute(
            config={
                "to": ["a@example.com", "b@example.com"],
                "subject": "Hello",
                "body": "<b>Hi</b>",
                "body_type": "html",
            },
            context={},
        )

    ssl_cls.assert_called_once_with("mail.example.com", 465, timeout=5)
    mock_server.starttls.assert_not_called()
    mock_server.login.assert_not_called()
    assert result["to"] == ["a@example.com", "b@example.com"]


def test_smtp_connector_requires_host_and_fields():
    connector = SMTPConnector(
        host="",
        port=587,
        username="",
        password="",
        from_email="noreply@example.com",
        use_tls=False,
        use_ssl=False,
        timeout=5,
    )
    with pytest.raises(ConnectorError, match="SMTP_HOST"):
        connector.execute({"to": "a@b.com", "subject": "Hi", "body": "Body"}, {})

    configured = SMTPConnector(
        host="localhost",
        port=1025,
        username="",
        password="",
        from_email="noreply@example.com",
        use_tls=False,
        use_ssl=False,
        timeout=5,
    )
    with pytest.raises(ConnectorError, match="'to'"):
        configured.execute({"subject": "Hi", "body": "Body"}, {})
    with pytest.raises(ConnectorError, match="'subject'"):
        configured.execute({"to": "a@b.com", "subject": "", "body": "Body"}, {})
    with pytest.raises(ConnectorError, match="'body_type'"):
        configured.execute(
            {"to": "a@b.com", "subject": "Hi", "body": "Body", "body_type": "xml"}, {}
        )
