"""Source management endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_ingestion_service
from app.database.repositories import SourceRepository
from app.schemas.source import SourceCreate, SourceListResponse, SourceResponse
from app.services.ingestion_service import ConflictError, IngestionService

router = APIRouter(prefix="/sources", tags=["Sources"])


@router.post("", response_model=SourceResponse, status_code=status.HTTP_201_CREATED)
def create_source(
    payload: SourceCreate,
    session: Session = Depends(get_db_session),
    service: IngestionService = Depends(get_ingestion_service),
) -> SourceResponse:
    """Register a new website, API, PDF, CSV, or JSON data source."""
    try:
        source = service.register_source(session, payload)
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return SourceResponse.model_validate(source)


@router.get("", response_model=SourceListResponse)
def list_sources(
    source_type: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_db_session),
) -> SourceListResponse:
    """List registered data sources with pagination and optional filtering."""
    offset = (page - 1) * page_size
    items, total = SourceRepository(session).list_sources(
        source_type=source_type,
        is_active=is_active,
        offset=offset,
        limit=page_size,
    )
    return SourceListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[SourceResponse.model_validate(item) for item in items],
    )


@router.get("/{source_id}", response_model=SourceResponse)
def get_source(
    source_id: uuid.UUID,
    session: Session = Depends(get_db_session),
) -> SourceResponse:
    """Retrieve a single registered source by ID."""
    source = SourceRepository(session).get_by_id(source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return SourceResponse.model_validate(source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(
    source_id: uuid.UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    """Delete a registered source and its associated records."""
    repo = SourceRepository(session)
    source = repo.get_by_id(source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    repo.delete(source)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
