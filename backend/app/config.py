from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = (
        "postgresql+psycopg2://bpa_user:bpa_password@postgres:5432/bpa_db"
    )
    redis_url: str = "redis://redis:6379/0"
    cors_origins: str = "http://localhost:5173"

    # Optional target database for database connector actions (defaults to database_url)
    connector_database_url: str = ""

    # SMTP connector credentials
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    smtp_timeout: int = 10

    # Approval link settings
    frontend_url: str = "http://localhost:5173"
    approval_token_ttl_minutes: int = 60

    # Action retry settings (exponential backoff)
    action_max_retries: int = 3
    action_retry_base_delay_seconds: int = 2
    action_retry_max_delay_seconds: int = 60

    # IMAP email trigger settings
    imap_host: str = ""
    imap_port: int = 993
    imap_username: str = ""
    imap_password: str = ""
    imap_mailbox: str = "INBOX"
    imap_use_ssl: bool = True
    imap_search_criteria: str = "UNSEEN"
    imap_mark_seen: bool = True
    imap_timeout: int = 15
    imap_poll_interval_seconds: int = 30

    # Google Sheets connector credentials (file path or raw JSON)
    google_service_account_file: str = ""
    google_service_account_json: str = ""

    # Role-based API keys (stored in .env)
    admin_api_key: str = ""
    manager_api_key: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
