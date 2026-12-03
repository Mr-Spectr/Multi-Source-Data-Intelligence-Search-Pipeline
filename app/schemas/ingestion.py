"""Pydantic schemas for ingestion jobs, errors, and job submission."""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class IngestionStartRequest(BaseModel):
    """Request payload to enqueue an asynchronous ingestion job."""

    source_id: uuid.UUID
    job_type: str | None = Field(default=None, max_length=50)
    source_url: str | None = Field(default=None, max_length=2048)
    configuration: dict[str, Any] = Field(default_factory=dict)


class IngestionErrorResponse(BaseModel):
    """Recorded error for an ingestion job."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    document_reference: str | None = None
    error_type: str
    error_message: str
    created_at: datetime


class IngestionJobResponse(BaseModel):
    """Detailed ingestion job status and statistics."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    status: str
    job_type: str
    total_records: int
    processed_records: int
    inserted_records: int
    updated_records: int
    skipped_records: int
    failed_records: int
    statistics: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    errors: list[IngestionErrorResponse] = Field(default_factory=list)


class IngestionStartResponse(BaseModel):
    """HTTP 202 Accepted response for submitted ingestion jobs."""

    job_id: uuid.UUID
    source_id: uuid.UUID
    status: str
    job_type: str
    message: str


class IngestionJobListResponse(BaseModel):
    """Paginated list of ingestion jobs."""

    total: int
    page: int
    page_size: int
    items: list[IngestionJobResponse]
