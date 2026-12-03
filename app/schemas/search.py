"""Pydantic schemas for OpenSearch search queries and responses."""

from typing import Any
import uuid

from pydantic import BaseModel, Field


class SearchHitResponse(BaseModel):
    """Single document result returned from OpenSearch."""

    document_id: uuid.UUID
    source_id: uuid.UUID
    title: str | None = None
    content: str
    source_type: str
    source_url: str | None = None
    content_type: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    score: float | None = None
    highlights: dict[str, list[str]] = Field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None


class SearchResponse(BaseModel):
    """Paginated search result response."""

    total: int
    page: int
    page_size: int
    results: list[SearchHitResponse]


class ReindexResponse(BaseModel):
    """Result summary for OpenSearch re-indexing from PostgreSQL."""

    indexed_count: int
    failed_count: int
    failed_items: list[dict[str, Any]] = Field(default_factory=list)
