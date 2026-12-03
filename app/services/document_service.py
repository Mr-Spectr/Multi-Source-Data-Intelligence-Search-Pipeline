"""Service layer for document retrieval and synchronized deletion."""

import uuid

from opensearchpy import OpenSearch
from sqlalchemy.orm import Session

from app.database.models import Document
from app.database.repositories import DocumentRepository
from app.search.index_manager import OpenSearchIndexManager
from app.services.ingestion_service import NotFoundError


class DocumentService:
    """Read and delete documents across PostgreSQL and OpenSearch."""

    def __init__(self, *, opensearch_client: OpenSearch, index_name: str) -> None:
        self.index_manager = OpenSearchIndexManager(opensearch_client, index_name=index_name)

    def list_documents(
        self,
        session: Session,
        *,
        source_id: uuid.UUID | None = None,
        source_type: str | None = None,
        content_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Document], int]:
        offset = max(0, (page - 1) * page_size)
        return DocumentRepository(session).list_documents(
            source_id=source_id,
            source_type=source_type,
            content_type=content_type,
            offset=offset,
            limit=page_size,
        )

    def get_document(self, session: Session, document_id: uuid.UUID) -> Document:
        doc = DocumentRepository(session).get_by_id(document_id)
        if doc is None:
            raise NotFoundError(f"Document '{document_id}' not found")
        _ = doc.versions  # Load version history cleanly before session closes
        return doc

    def delete_document(self, session: Session, document_id: uuid.UUID) -> None:
        repo = DocumentRepository(session)
        doc = repo.get_by_id(document_id)
        if doc is None:
            raise NotFoundError(f"Document '{document_id}' not found")
        repo.delete(doc)
        session.commit()
        try:
            self.index_manager.delete_document(document_id, refresh=True)
        except Exception:
            # PostgreSQL deletion is authoritative; search index cleanup can be re-synced.
            pass
