from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.connectors import (
    BaseConnector,
    ConnectorError,
    GoogleSheetsConnector,
    get_connector,
    has_connector,
)
from app.services.imap_trigger import (
    build_message_key,
    email_matches_trigger,
    parse_imap_message,
)
from app.services.retries import is_temporary_error


def test_google_sheets_registered_under_common_interface():
    assert has_connector("google_sheets") is True
    assert isinstance(get_connector("google_sheets"), BaseConnector)


def test_google_sheets_append_and_read_and_update():
    mock_values = MagicMock()
    mock_values.append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Sheet1!A2:C2", "updatedRows": 1}
    }
    mock_values.get.return_value.execute.return_value = {
        "range": "Sheet1!A1:C2",
        "values": [["id", "amount"], ["ORD-1", "1500"]],
    }
    mock_values.update.return_value.execute.return_value = {
        "updatedRange": "Sheet1!A2:B2",
        "updatedRows": 1,
    }

    mock_service = MagicMock()
    mock_service.spreadsheets.return_value.values.return_value = mock_values

    connector = GoogleSheetsConnector(service=mock_service)

    append_res = connector.execute(
        config={
            "operation": "append",
            "spreadsheet_id": "sheet-123",
            "range": "Sheet1!A:C",
            "values": ["{{order_id}}", "{{amount}}", "processed"],
        },
        context={"order_id": "ORD-1", "amount": 1500},
    )
    assert append_res == {
        "connector": "google_sheets",
        "operation": "append",
        "spreadsheet_id": "sheet-123",
        "range": "Sheet1!A:C",
        "updated_range": "Sheet1!A2:C2",
        "updated_rows": 1,
    }
    mock_values.append.assert_called_once_with(
        spreadsheetId="sheet-123",
        range="Sheet1!A:C",
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body={"values": [["ORD-1", 1500, "processed"]]},
    )

    read_res = connector.execute(
        config={
            "operation": "read",
            "spreadsheet_id": "sheet-123",
            "range": "Sheet1!A1:C2",
        },
        context={},
    )
    assert read_res["row_count"] == 2
    assert read_res["values"][1] == ["ORD-1", "1500"]

    update_res = connector.execute(
        config={
            "operation": "update",
            "spreadsheet_id": "sheet-123",
            "range": "Sheet1!A2:B2",
            "values": [["ORD-1", 2000]],
        },
        context={},
    )
    assert update_res["updated_rows"] == 1


def test_google_sheets_validation():
    connector = GoogleSheetsConnector(service=MagicMock())
    with pytest.raises(ConnectorError, match="operation"):
        connector.execute({"operation": "delete", "spreadsheet_id": "s", "range": "A1"}, {})
    with pytest.raises(ConnectorError, match="spreadsheet_id"):
        connector.execute({"operation": "read", "spreadsheet_id": "  ", "range": "A1"}, {})
    with pytest.raises(ConnectorError, match="range"):
        connector.execute({"operation": "read", "spreadsheet_id": "s", "range": ""}, {})
    with pytest.raises(ConnectorError, match="values"):
        connector.execute({"operation": "append", "spreadsheet_id": "s", "range": "A:B", "values": []}, {})


def test_google_api_429_and_5xx_are_temporary_errors():
    rate_limit = Exception("quota exceeded")
    rate_limit.resp = SimpleNamespace(status=429)
    wrapped_429 = ConnectorError("sheets failed")
    wrapped_429.__cause__ = rate_limit
    assert is_temporary_error(wrapped_429) is True

    bad_req = Exception("invalid range")
    bad_req.resp = SimpleNamespace(status=400)
    wrapped_400 = ConnectorError("sheets failed")
    wrapped_400.__cause__ = bad_req
    assert is_temporary_error(wrapped_400) is False


def test_parse_imap_message_and_message_key_dedup():
    raw_email = (
        b"Message-ID: <abc-123@vendor.example>\r\n"
        b"From: Billing <billing@vendor.example>\r\n"
        b"To: inbox@company.example\r\n"
        b"Subject: Invoice #INV-99\r\n"
        b"Date: Mon, 21 Dec 2026 10:00:00 +0000\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Please process invoice INV-99.\r\n"
    )
    parsed = parse_imap_message(raw_email, uid="42", mailbox="INBOX")
    assert parsed["message_key"] == "<abc-123@vendor.example>"
    assert parsed["subject"] == "Invoice #INV-99"
    assert "INV-99" in parsed["body"]

    # Fallback key is deterministic when Message-ID is absent
    key_a = build_message_key(
        message_id="",
        mailbox="INBOX",
        uid="7",
        sender="a@b.com",
        subject="Test",
        date_header="Mon, 21 Dec 2026 10:00:00 +0000",
    )
    key_b = build_message_key(
        message_id="",
        mailbox="INBOX",
        uid="7",
        sender="a@b.com",
        subject="Test",
        date_header="Mon, 21 Dec 2026 10:00:00 +0000",
    )
    assert key_a == key_b and key_a.startswith("sha256:")


def test_email_matches_trigger_filters():
    email_data = {
        "subject": "Invoice #1042 from Acme",
        "from": "billing@acme.example",
    }
    assert email_matches_trigger(email_data, {"type": "imap"}) is True
    assert email_matches_trigger(email_data, {"type": "imap", "subject_contains": "invoice"}) is True
    assert email_matches_trigger(email_data, {"type": "imap", "from_contains": "@acme.example"}) is True
    assert email_matches_trigger(email_data, {"type": "imap", "subject_contains": "receipt"}) is False
    assert email_matches_trigger(email_data, {"type": "imap", "from_contains": "@other.example"}) is False
