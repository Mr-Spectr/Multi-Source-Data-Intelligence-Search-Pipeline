"""API routes package."""

from fastapi import APIRouter

from app.api.routes.documents import router as documents_router
from app.api.routes.ingestion import router as ingestion_router
from app.api.routes.search import router as search_router
from app.api.routes.sources import router as sources_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(sources_router)
api_v1_router.include_router(ingestion_router)
api_v1_router.include_router(documents_router)
api_v1_router.include_router(search_router)

__all__ = ["api_v1_router"]
