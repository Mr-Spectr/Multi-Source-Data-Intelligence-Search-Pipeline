"""FastAPI dependency injection providers."""

from typing import Iterator

from fastapi import Depends, Request
from opensearchpy import OpenSearch
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_session_factory
from app.messaging.publisher import RabbitMQPublisher
from app.search.index_manager import OpenSearchIndexManager
from app.search.opensearch_client import create_opensearch_client
from app.search.search_service import SearchService
from app.services.document_service import DocumentService
from app.services.ingestion_service import IngestionService


def get_app_settings(request: Request) -> Settings:
    """Return Settings attached to app.state or fallback to global cached settings."""
    return getattr(request.app.state, "settings", None) or get_settings()


def get_db_session(request: Request) -> Iterator[Session]:
    """Yield a managed SQLAlchemy session using app-configured session factory."""
    factory = getattr(request.app.state, "session_factory", None) or get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()


def get_opensearch_client(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> OpenSearch:
    """Return OpenSearch client attached to app.state or build a default one."""
    client = getattr(request.app.state, "opensearch_client", None)
    if client is None:
        client = create_opensearch_client(settings)
        request.app.state.opensearch_client = client
    return client


def get_rabbitmq_publisher(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> RabbitMQPublisher:
    """Return RabbitMQPublisher configured for the application."""
    publisher = getattr(request.app.state, "rabbitmq_publisher", None)
    if publisher is None:
        publisher = RabbitMQPublisher(settings=settings)
        request.app.state.rabbitmq_publisher = publisher
    return publisher


def get_ingestion_service(
    settings: Settings = Depends(get_app_settings),
    publisher: RabbitMQPublisher = Depends(get_rabbitmq_publisher),
) -> IngestionService:
    return IngestionService(settings=settings, publisher=publisher)


def get_document_service(
    settings: Settings = Depends(get_app_settings),
    os_client: OpenSearch = Depends(get_opensearch_client),
) -> DocumentService:
    return DocumentService(
        opensearch_client=os_client,
        index_name=settings.opensearch_index_name,
    )


def get_search_service(
    settings: Settings = Depends(get_app_settings),
    os_client: OpenSearch = Depends(get_opensearch_client),
) -> SearchService:
    return SearchService(client=os_client, index_name=settings.opensearch_index_name)


def get_index_manager(
    settings: Settings = Depends(get_app_settings),
    os_client: OpenSearch = Depends(get_opensearch_client),
) -> OpenSearchIndexManager:
    return OpenSearchIndexManager(client=os_client, index_name=settings.opensearch_index_name)
