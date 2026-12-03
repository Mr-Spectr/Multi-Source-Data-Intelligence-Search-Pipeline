"""Standardized internal document model and base connector interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import hashlib
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, model_validator

SourceType = Literal["website", "api", "pdf", "csv", "json"]


def compute_content_hash(content: str) -> str:
    """Return deterministic SHA-256 hex digest of normalized content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class StandardDocument(BaseModel):
    """Common internal document structure produced by every connector."""

    document_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    source_id: uuid.UUID
    source_type: SourceType
    source_name: str
    source_url: str | None = None
    title: str | None = None
    content: str
    raw_content: str | None = None
    content_type: str = "document"
    content_hash: str = ""
    metadata: dict[str, Any] = Field(
        default_factory=lambda: {
            "author": None,
            "published_date": None,
            "page_number": None,
        }
    )

    @model_validator(mode="after")
    def ensure_content_hash(self) -> "StandardDocument":
        if not self.content_hash:
            self.content_hash = compute_content_hash(self.content)
        return self


@dataclass
class ConnectorErrorRecord:
    """Structured error captured during connector extraction without aborting whole job."""

    error_type: str
    error_message: str
    document_reference: str | None = None


@dataclass
class ConnectorResult:
    """Output bundle returned by connectors to workers and pipelines."""

    documents: list[StandardDocument] = field(default_factory=list)
    errors: list[ConnectorErrorRecord] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


class BaseConnector(ABC):
    """Abstract base class for all source ingestion connectors."""

    source_type: SourceType

    @abstractmethod
    def extract(self) -> ConnectorResult:
        """Execute extraction and return standardized documents, errors, and stats."""
        raise NotImplementedError
