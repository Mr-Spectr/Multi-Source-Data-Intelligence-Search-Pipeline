"""Validation rules for standardized documents prior to persistence."""

import json
from typing import Sequence
from urllib.parse import urlparse

from app.connectors.base import StandardDocument

VALID_SOURCE_TYPES = frozenset({"website", "api", "pdf", "csv", "json"})


class DocumentValidationError(ValueError):
    """Raised when one or more validation rules fail on a StandardDocument."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


class DocumentValidator:
    """Validate source type, required fields, URLs, content bounds, and metadata."""

    def __init__(self, *, min_content_length: int = 1, max_content_length: int = 5_000_000) -> None:
        self.min_content_length = min_content_length
        self.max_content_length = max_content_length

    def validate(self, doc: StandardDocument) -> list[str]:
        """Return list of validation errors (empty list if valid)."""
        errors: list[str] = []

        if doc.source_type not in VALID_SOURCE_TYPES:
            errors.append(f"Unsupported source_type '{doc.source_type}'")

        if not doc.source_name or not doc.source_name.strip():
            errors.append("source_name must be non-empty")

        content_len = len(doc.content.strip()) if doc.content else 0
        if content_len < self.min_content_length:
            errors.append(
                f"content length ({content_len}) is below minimum ({self.min_content_length})"
            )
        elif content_len > self.max_content_length:
            errors.append(
                f"content length ({content_len}) exceeds maximum ({self.max_content_length})"
            )

        if not doc.content_hash or len(doc.content_hash) != 64:
            errors.append("content_hash must be a valid 64-character SHA-256 hex digest")

        if doc.source_url is not None:
            parsed = urlparse(doc.source_url)
            if parsed.scheme not in {"http", "https", "file"}:
                errors.append(f"Invalid source_url scheme '{parsed.scheme}'")
            if parsed.scheme in {"http", "https"} and not parsed.netloc:
                errors.append("HTTP(S) source_url must include a host")

        if not isinstance(doc.metadata, dict):
            errors.append("metadata must be a dictionary")
        else:
            try:
                json.dumps(doc.metadata, default=str)
            except (TypeError, ValueError) as exc:
                errors.append(f"metadata is not JSON-serializable: {exc}")

        return errors

    def assert_valid(self, doc: StandardDocument) -> None:
        errors = self.validate(doc)
        if errors:
            raise DocumentValidationError(errors)
