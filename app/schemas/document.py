"""Pydantic schemas for normalized documents and version history."""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class DocumentVersionResponse(BaseModel):
    """Historical snapshot of a document version."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    version_number: int
    content_hash: str
    created_at: datetime


class DocumentResponse(BaseModel):
    """Normalized stored document representation."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    source_id: uuid.UUID
    source_type: str
    source_url: str | None = None
    title: str | None = None
    content: str
    raw_content: str | None = None
    content_hash: str
    content_type: str
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="doc_metadata")
    search_indexed: bool
    search_index_error: str | None = None
    created_at: datetime
    updated_at: datetime
    versions: list[DocumentVersionResponse] = Field(default_factory=list)


class DocumentListResponse(BaseModel):
    """Paginated list of documents."""

    total: int
    page: int
    page_size: int
    items: list[DocumentResponse]
