"""Phase 1 tests: configuration, structured logging, security controls, and /health endpoint."""

import io
import json
import logging

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings, reset_settings_cache
from app.core.logging import StructuredJsonFormatter, configure_logging, get_logger, log_context
from app.core.security import (
    FileValidationError,
    URLValidationError,
    mask_sensitive_data,
    validate_external_url,
    validate_upload_file,
)
from app.main import create_app


def test_settings_defaults_and_properties(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_settings_cache()
    monkeypatch.setenv("POSTGRES_USER", "testuser")
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpass")
    monkeypatch.setenv("POSTGRES_DB", "testdb")
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "10")

    settings = get_settings()
    assert "postgresql+psycopg2://testuser:testpass@localhost:5432/testdb" == settings.database_url
    assert settings.max_upload_size_bytes == 10 * 1024 * 1024
    assert settings.allowed_upload_extensions_set == {".pdf", ".csv", ".json"}
    assert settings.opensearch_url == "http://localhost:9200"
    reset_settings_cache()


def test_structured_logging_and_redaction() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(StructuredJsonFormatter())

    test_logger = logging.getLogger("test.structured")
    test_logger.handlers = [handler]
    test_logger.setLevel(logging.INFO)
    test_logger.propagate = False

    with log_context(job_id="job-123", source_id="src-456", component="worker"):
        test_logger.info(
            "Fetched endpoint with Authorization: Bearer super-secret-token",
            extra={"event": "api_fetch", "api_key": "secret-key-value", "status": 200},
        )

    output = stream.getvalue().strip()
    record = json.loads(output)
    assert record["level"] == "INFO"
    assert record["job_id"] == "job-123"
    assert record["source_id"] == "src-456"
    assert record["component"] == "worker"
    assert record["event"] == "api_fetch"
    assert "super-secret-token" not in output
    assert "secret-key-value" not in output
    assert record["context"]["api_key"] == "***REDACTED***"
    assert record["context"]["status"] == 200


def test_configure_logging_smoke() -> None:
    configure_logging(level="DEBUG", log_format="json")
    logger = get_logger("app.test")
    assert logger.getEffectiveLevel() <= logging.DEBUG


def test_url_validation_allows_public_and_blocks_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    # Public hostname resolving to a public IP
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )
    assert validate_external_url("https://example.com/articles") == "https://example.com/articles"

    # Blocks non-HTTP schemes
    with pytest.raises(URLValidationError):
        validate_external_url("file:///etc/passwd")

    # Blocks loopback, localhost, and private IPs
    for bad_url in (
        "http://127.0.0.1:8000/admin",
        "http://localhost:9200",
        "http://10.0.0.5/internal",
        "http://169.254.169.254/latest/meta-data/",
        "https://user:pass@example.com/",
    ):
        with pytest.raises(URLValidationError):
            validate_external_url(bad_url)

    # Blocks DNS rebinding / hostname resolving to loopback IP
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("127.0.0.1", 0))],
    )
    with pytest.raises(URLValidationError):
        validate_external_url("https://rebind.example.com/")

    # Explicit private network opt-in works for local test fixtures
    assert (
        validate_external_url("http://127.0.0.1:8080/page", allow_private_networks=True)
        == "http://127.0.0.1:8080/page"
    )


def test_upload_file_validation_and_masking() -> None:
    assert (
        validate_upload_file(
            "../../etc/sample.csv",
            1024,
            max_size_bytes=1024 * 1024,
            allowed_extensions={".pdf", ".csv", ".json"},
        )
        == "sample.csv"
    )

    with pytest.raises(FileValidationError):
        validate_upload_file(
            "malware.exe",
            100,
            max_size_bytes=1024,
            allowed_extensions={".pdf", ".csv", ".json"},
        )

    with pytest.raises(FileValidationError):
        validate_upload_file(
            "huge.pdf",
            2048,
            max_size_bytes=1024,
            allowed_extensions={".pdf", ".csv", ".json"},
        )

    masked = mask_sensitive_data({"token": "abc", "nested": {"password": "xyz", "ok": 1}})
    assert masked == {"token": "***REDACTED***", "nested": {"password": "***REDACTED***", "ok": 1}}


def test_health_endpoint() -> None:
    test_settings = Settings(app_env="test", log_format="text")
    app = create_app(settings=test_settings)
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert body["checks"]["api"] == "healthy"
    assert body["checks"]["opensearch_index"] == "data_intelligence_documents"
