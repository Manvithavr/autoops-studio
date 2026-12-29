from email.message import EmailMessage
import smtplib
from typing import Any

from app.connectors.base import BaseConnector, ConnectorError, render_template


class SMTPConnector(BaseConnector):
    """Sends email messages via SMTP using credentials from environment settings."""

    connector_type = "smtp"

    def __init__(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        from_email: str | None = None,
        use_tls: bool | None = None,
        use_ssl: bool | None = None,
        timeout: int | None = None,
    ) -> None:
        self._overrides = {
            "host": host,
            "port": port,
            "username": username,
            "password": password,
            "from_email": from_email,
            "use_tls": use_tls,
            "use_ssl": use_ssl,
            "timeout": timeout,
        }

    def _resolve_settings(self) -> dict[str, Any]:
        if all(val is not None for val in self._overrides.values()):
            return dict(self._overrides)

        from app.config import settings

        return {
            "host": self._overrides["host"] if self._overrides["host"] is not None else settings.smtp_host,
            "port": self._overrides["port"] if self._overrides["port"] is not None else settings.smtp_port,
            "username": self._overrides["username"] if self._overrides["username"] is not None else settings.smtp_username,
            "password": self._overrides["password"] if self._overrides["password"] is not None else settings.smtp_password,
            "from_email": self._overrides["from_email"] if self._overrides["from_email"] is not None else settings.smtp_from_email,
            "use_tls": self._overrides["use_tls"] if self._overrides["use_tls"] is not None else settings.smtp_use_tls,
            "use_ssl": self._overrides["use_ssl"] if self._overrides["use_ssl"] is not None else settings.smtp_use_ssl,
            "timeout": self._overrides["timeout"] if self._overrides["timeout"] is not None else settings.smtp_timeout,
        }

    @staticmethod
    def _normalize_recipients(raw: Any, context: dict[str, Any], field_name: str) -> list[str]:
        if raw is None:
            return []
        if isinstance(raw, str):
            rendered = render_template(raw, context).strip()
            return [rendered] if rendered else []
        if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
            result = [render_template(item, context).strip() for item in raw]
            return [addr for addr in result if addr]
        raise ConnectorError(f"SMTP action '{field_name}' must be a string or list of strings.")

    def execute(self, config: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(config, dict):
            raise ConnectorError("SMTP action config must be a JSON object.")

        cfg = self._resolve_settings()
        host = cfg["host"]
        port = cfg["port"]
        username = cfg["username"]
        password = cfg["password"]
        use_tls = cfg["use_tls"]
        use_ssl = cfg["use_ssl"]
        timeout = cfg["timeout"]

        if not host:
            raise ConnectorError("SMTP_HOST is not configured in environment.")

        from_raw = config.get("from") or cfg["from_email"]
        from_email = render_template(from_raw, context).strip() if isinstance(from_raw, str) else ""
        if not from_email:
            raise ConnectorError("SMTP sender address is not configured (SMTP_FROM_EMAIL or 'from').")

        to_list = self._normalize_recipients(config.get("to"), context, "to")
        if not to_list:
            raise ConnectorError("SMTP action requires at least one recipient in 'to'.")

        cc_list = self._normalize_recipients(config.get("cc"), context, "cc")

        raw_subject = config.get("subject")
        if not isinstance(raw_subject, str) or not raw_subject.strip():
            raise ConnectorError("SMTP action requires a non-empty string 'subject'.")
        subject = render_template(raw_subject, context)

        raw_body = config.get("body")
        if not isinstance(raw_body, str):
            raise ConnectorError("SMTP action requires a string 'body'.")
        body = render_template(raw_body, context)

        body_type = config.get("body_type", "plain")
        if body_type not in ("plain", "html"):
            raise ConnectorError("SMTP action 'body_type' must be 'plain' or 'html'.")

        msg = EmailMessage()
        msg["From"] = from_email
        msg["To"] = ", ".join(to_list)
        if cc_list:
            msg["Cc"] = ", ".join(cc_list)
        msg["Subject"] = subject
        msg.set_content(body, subtype=body_type)

        try:
            if use_ssl:
                with smtplib.SMTP_SSL(host, port, timeout=timeout) as server:
                    if username:
                        server.login(username, password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=timeout) as server:
                    if use_tls:
                        server.starttls()
                    if username:
                        server.login(username, password)
                    server.send_message(msg)
        except Exception as exc:
            # Never include SMTP password in error messages
            raise ConnectorError(f"SMTP action failed: {exc.__class__.__name__}: {exc}") from exc

        return {
            "connector": self.connector_type,
            "sent": True,
            "from": from_email,
            "to": to_list,
            "cc": cc_list,
            "subject": subject,
            "host": host,
            "port": port,
        }
