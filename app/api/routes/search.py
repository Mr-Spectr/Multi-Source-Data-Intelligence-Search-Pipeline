"""OpenSearch full-text search and index synchronization endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_index_manager, get_search_service
from app.schemas.search import ReindexResponse, SearchResponse
from app.search.index_manager import OpenSearchIndexManager
from app.search.search_service import SearchService, SortOrder

router = APIRouter(prefix="/search", tags=["Search"])


@router.get("", response_model=SearchResponse)
def search_documents(
    q: str | None = Query(default=None, description="Full-text search query"),
    source_type: str | None = Query(default=None),
    content_type: str | None = Query(default=None),
    source_id: uuid.UUID | None = Query(default=None),
    source_url: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: SortOrder = Query(default="relevance"),
    search_service: SearchService = Depends(get_search_service),
) -> SearchResponse:
    """Search indexed documents in OpenSearch with filters, pagination, sorting, and highlights."""
    result = search_service.search(
        q=q,
        source_type=source_type,
        content_type=content_type,
        source_id=source_id,
        source_url=source_url,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
    )
    return SearchResponse.model_validate(result)


@router.post("/reindex", response_model=ReindexResponse)
def reindex_from_postgres(
    recreate_index: bool = Query(default=False),
    session: Session = Depends(get_db_session),
    index_manager: OpenSearchIndexManager = Depends(get_index_manager),
) -> ReindexResponse:
    """Rebuild or reconcile the OpenSearch index from authoritative PostgreSQL data."""
    res = index_manager.reindex_all_from_postgres(
        session, recreate_index=recreate_index, refresh=True
    )
    session.commit()
    return ReindexResponse(
        indexed_count=len(res.succeeded_ids),
        failed_count=len(res.failed_items),
        failed_items=res.failed_items,
    )
