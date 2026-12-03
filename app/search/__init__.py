"""OpenSearch client, index management, synchronization, and full-text search service."""

from app.search.index_manager import (
    DOCUMENT_INDEX_MAPPINGS,
    BulkIndexResult,
    OpenSearchIndexManager,
    document_to_os_payload,
)
from app.search.opensearch_client import check_opensearch_health, create_opensearch_client
from app.search.search_service import SearchService

__all__ = [
    "BulkIndexResult",
    "DOCUMENT_INDEX_MAPPINGS",
    "OpenSearchIndexManager",
    "SearchService",
    "check_opensearch_health",
    "create_opensearch_client",
    "document_to_os_payload",
]
