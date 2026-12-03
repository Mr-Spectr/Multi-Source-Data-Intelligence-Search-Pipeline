"""Pydantic schemas for data source management."""

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.security import mask_sensitive_data

SourceTypeLiteral = Literal["website", "api", "pdf", "csv", "json"]


class SourceCreate(BaseModel):
    """Request schema to register a new ingestion source."""

    source_name: str = Field(..., min_length=1, max_length=255)
    source_type: SourceTypeLiteral
    source_url: str | None = Field(default=None, max_length=2048)
    configuration: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_url_requirement(self) -> "SourceCreate":
        if self.source_type in {"website", "api"} and not self.source_url:
            raise ValueError(f"source_url is required for source_type '{self.source_type}'")
        return self


class SourceResponse(BaseModel):
    """Response representation of a registered data source."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_name: str
    source_type: str
    source_url: str | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def redact_configuration(self) -> "SourceResponse":
        self.configuration = mask_sensitive_data(self.configuration)
        return self


class SourceListResponse(BaseModel):
    """Paginated list of data sources."""

    total: int
    page: int
    page_size: int
    items: list[SourceResponse]
