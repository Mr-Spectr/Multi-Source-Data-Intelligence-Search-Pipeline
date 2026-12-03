"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings backed by environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = Field(default="Multi-Source Data Intelligence & Search Pipeline")
    app_env: Literal["development", "test", "staging", "production"] = Field(default="development")
    app_debug: bool = Field(default=False)
    app_host: str = Field(default="0.0.0.0")
    app_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = Field(default="INFO")
    log_format: Literal["json", "text"] = Field(default="json")

    # PostgreSQL
    postgres_host: str = Field(default="localhost")
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = Field(default="data_intelligence")
    postgres_user: str = Field(default="postgres")
    postgres_password: str = Field(default="postgres")
    database_url_override: str | None = Field(default=None, alias="DATABASE_URL")

    # RabbitMQ
    rabbitmq_host: str = Field(default="localhost")
    rabbitmq_port: int = Field(default=5672, ge=1, le=65535)
    rabbitmq_user: str = Field(default="guest")
    rabbitmq_password: str = Field(default="guest")
    rabbitmq_vhost: str = Field(default="/")
    rabbitmq_url_override: str | None = Field(default=None, alias="RABBITMQ_URL")
    rabbitmq_queue_name: str = Field(default="ingestion.jobs")
    rabbitmq_exchange_name: str = Field(default="ingestion.exchange")
    rabbitmq_dlq_name: str = Field(default="ingestion.jobs.dlq")
    rabbitmq_max_retries: int = Field(default=3, ge=0, le=20)

    # OpenSearch
    opensearch_host: str = Field(default="localhost")
    opensearch_port: int = Field(default=9200, ge=1, le=65535)
    opensearch_scheme: Literal["http", "https"] = Field(default="http")
    opensearch_user: str | None = Field(default="admin")
    opensearch_password: str | None = Field(default="admin")
    opensearch_index_name: str = Field(default="data_intelligence_documents")
    opensearch_use_ssl: bool = Field(default=False)
    opensearch_verify_certs: bool = Field(default=False)

    # Security & Limits
    max_upload_size_mb: int = Field(default=25, ge=1, le=500)
    allowed_upload_extensions: str = Field(default=".pdf,.csv,.json")
    request_timeout_seconds: int = Field(default=15, ge=1, le=300)
    max_retries: int = Field(default=3, ge=0, le=10)
    allow_private_networks: bool = Field(default=False)
    upload_dir: str = Field(default="data/uploads")

    # Optional External Connector Credentials
    external_api_bearer_token: str | None = Field(default=None)
    external_api_key: str | None = Field(default=None)

    @property
    def database_url(self) -> str:
        """Return effective SQLAlchemy PostgreSQL connection URL."""
        if self.database_url_override:
            return self.database_url_override
        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg2://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def rabbitmq_url(self) -> str:
        """Return effective AMQP connection URL."""
        if self.rabbitmq_url_override:
            return self.rabbitmq_url_override
        user = quote_plus(self.rabbitmq_user)
        password = quote_plus(self.rabbitmq_password)
        vhost = quote_plus(self.rabbitmq_vhost)
        return f"amqp://{user}:{password}@{self.rabbitmq_host}:{self.rabbitmq_port}/{vhost}"

    @property
    def opensearch_url(self) -> str:
        """Return OpenSearch base URL."""
        return f"{self.opensearch_scheme}://{self.opensearch_host}:{self.opensearch_port}"

    @property
    def max_upload_size_bytes(self) -> int:
        """Return upload size limit in bytes."""
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def allowed_upload_extensions_set(self) -> set[str]:
        """Return normalized lowercase set of permitted file extensions."""
        return {
            ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
            for ext in self.allowed_upload_extensions.split(",")
            if ext.strip()
        }

    @property
    def upload_path(self) -> Path:
        """Return Path object for local uploaded files."""
        return Path(self.upload_dir)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear cached settings (primarily for tests)."""
    get_settings.cache_clear()
