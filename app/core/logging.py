"""Structured logging configuration with correlation context and secret redaction."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any, Iterator

_job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)
_source_id_var: ContextVar[str | None] = ContextVar("source_id", default=None)
_component_var: ContextVar[str | None] = ContextVar("component", default=None)

_SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|bearer)",
    re.IGNORECASE,
)
_BEARER_VALUE_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]+", re.IGNORECASE)
_URL_CREDS_PATTERN = re.compile(r"(://[^:/@\s]+:)([^@/\s]+)(@)")


def _redact_string(value: str) -> str:
    """Mask inline secrets such as Bearer tokens or URL passwords."""
    redacted = _BEARER_VALUE_PATTERN.sub(r"\1***REDACTED***", value)
    redacted = _URL_CREDS_PATTERN.sub(r"\1***REDACTED***\3", redacted)
    return redacted


def _sanitize_value(key: str | None, value: Any) -> Any:
    """Recursively sanitize sensitive fields from structured log payloads."""
    if key and _SENSITIVE_KEY_PATTERN.search(key):
        return "***REDACTED***"
    if isinstance(value, dict):
        return {k: _sanitize_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(key, item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as JSON matching observability requirements."""

    _RESERVED_ATTRS = frozenset(
        {
            "name",
            "msg",
            "args",
            "levelname",
            "levelno",
            "pathname",
            "filename",
            "module",
            "exc_info",
            "exc_text",
            "stack_info",
            "lineno",
            "funcName",
            "created",
            "msecs",
            "relativeCreated",
            "thread",
            "threadName",
            "processName",
            "process",
            "message",
            "asctime",
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        message = _redact_string(record.getMessage())
        component = getattr(record, "component", None) or _component_var.get() or record.name
        event = getattr(record, "event", None) or message
        job_id = getattr(record, "job_id", None) or _job_id_var.get()
        source_id = getattr(record, "source_id", None) or _source_id_var.get()
        error_details = getattr(record, "error_details", None)

        if record.exc_info and not error_details:
            error_details = _redact_string(self.formatException(record.exc_info))
        elif error_details is not None:
            error_details = _sanitize_value("error_details", error_details)

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "component": component,
            "event": _redact_string(str(event)),
            "message": message,
            "job_id": str(job_id) if job_id else None,
            "source_id": str(source_id) if source_id else None,
            "error_details": error_details,
        }

        extra_fields: dict[str, Any] = {}
        for attr, val in record.__dict__.items():
            if attr in self._RESERVED_ATTRS or attr in {
                "component",
                "event",
                "job_id",
                "source_id",
                "error_details",
            }:
                continue
            extra_fields[attr] = _sanitize_value(attr, val)

        if extra_fields:
            payload["context"] = extra_fields

        return json.dumps(payload, default=str)


class PlainTextFormatter(logging.Formatter):
    """Readable plain-text formatter for local debugging when LOG_FORMAT=text."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        component = getattr(record, "component", None) or _component_var.get() or record.name
        job_id = getattr(record, "job_id", None) or _job_id_var.get() or "-"
        source_id = getattr(record, "source_id", None) or _source_id_var.get() or "-"
        msg = _redact_string(record.getMessage())
        base = f"{ts} [{record.levelname}] {component} (job={job_id}, source={source_id}): {msg}"
        if record.exc_info:
            base = f"{base}\n{_redact_string(self.formatException(record.exc_info))}"
        return base


def configure_logging(level: str = "INFO", log_format: str = "json") -> None:
    """Configure root logger with structured JSON or plain-text formatting."""
    root = logging.getLogger()
    root.setLevel(level.upper())

    for handler in list(root.handlers):
        root.removeHandler(handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    if log_format.lower() == "text":
        stream_handler.setFormatter(PlainTextFormatter())
    else:
        stream_handler.setFormatter(StructuredJsonFormatter())

    root.addHandler(stream_handler)

    for noisy in ("urllib3", "httpx", "httpcore", "pika", "scrapy"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a module logger."""
    return logging.getLogger(name)


@contextmanager
def log_context(
    *,
    job_id: str | None = None,
    source_id: str | None = None,
    component: str | None = None,
) -> Iterator[None]:
    """Bind correlation identifiers for the duration of a processing block."""
    tokens = []
    if job_id is not None:
        tokens.append((_job_id_var, _job_id_var.set(str(job_id))))
    if source_id is not None:
        tokens.append((_source_id_var, _source_id_var.set(str(source_id))))
    if component is not None:
        tokens.append((_component_var, _component_var.set(component)))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)
