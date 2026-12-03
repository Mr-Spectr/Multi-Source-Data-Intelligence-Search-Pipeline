"""OpenSearch index creation, mappings, bulk indexing, failure recovery, and re-indexing."""

from dataclasses import dataclass, field
from typing import Any
import uuid

from opensearchpy import OpenSearch, helpers
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.models import Document
from app.database.repositories import DocumentRepository

logger = get_logger(__name__)

DOCUMENT_INDEX_MAPPINGS: dict[str, Any] = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 0,
    },
    "mappings": {
        "properties": {
            "document_id": {"type": "keyword"},
            "source_id": {"type": "keyword"},
            "title": {
                "type": "text",
                "fields": {"keyword": {"type": "keyword", "ignore_above": 512}},
            },
            "content": {"type": "text"},
            "source_type": {"type": "keyword"},
            "source_url": {"type": "keyword"},
            "content_type": {"type": "keyword"},
            "metadata": {"type": "object", "dynamic": True},
            "created_at": {"type": "date"},
            "updated_at": {"type": "date"},
        }
    },
}


@dataclass
class BulkIndexResult:
    """Outcome summary of an OpenSearch bulk indexing operation."""

    succeeded_ids: list[uuid.UUID] = field(default_factory=list)
    failed_items: list[dict[str, Any]] = field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        return len(self.failed_items) > 0


def document_to_os_payload(doc: Document) -> dict[str, Any]:
    """Serialize a PostgreSQL Document ORM entity into an OpenSearch document body."""
    return {
        "document_id": str(doc.id),
        "source_id": str(doc.source_id),
        "title": doc.title,
        "content": doc.content,
        "source_type": doc.source_type,
        "source_url": doc.source_url,
        "content_type": doc.content_type,
        "metadata": doc.doc_metadata or {},
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


class OpenSearchIndexManager:
    """Manages index lifecycle, synchronization, partial failure recovery, and re-indexing."""

    def __init__(self, client: OpenSearch, index_name: str | None = None) -> None:
        self.client = client
        self.index_name = index_name or get_settings().opensearch_index_name

    def ensure_index(self) -> bool:
        """Create the OpenSearch index with explicit mappings if it does not exist."""
        if self.client.indices.exists(index=self.index_name):
            return False
        self.client.indices.create(index=self.index_name, body=DOCUMENT_INDEX_MAPPINGS)
        logger.info(
            "Created OpenSearch index",
            extra={"component": "opensearch", "event": "index_created", "index": self.index_name},
        )
        return True

    def index_document(self, doc: Document, *, session: Session | None = None, refresh: bool = False) -> None:
        """Index or update a single PostgreSQL document in OpenSearch."""
        self.ensure_index()
        payload = document_to_os_payload(doc)
        try:
            self.client.index(
                index=self.index_name,
                id=str(doc.id),
                body=payload,
                refresh=refresh,
            )
            if session is not None:
                DocumentRepository(session).mark_search_indexed([doc.id])
        except Exception as exc:
            if session is not None:
                DocumentRepository(session).mark_search_index_failed(doc.id, str(exc))
            raise

    def delete_document(self, document_id: uuid.UUID, *, refresh: bool = False) -> None:
        """Delete a document from OpenSearch, ignoring missing entries."""
        if not self.client.indices.exists(index=self.index_name):
            return
        self.client.delete(
            index=self.index_name,
            id=str(document_id),
            ignore=[404],
            refresh=refresh,
        )

    def bulk_index_documents(
        self,
        documents: list[Document],
        *,
        session: Session | None = None,
        refresh: bool = False,
    ) -> BulkIndexResult:
        """Bulk index documents and update PostgreSQL sync state per document."""
        result = BulkIndexResult()
        if not documents:
            return result

        self.ensure_index()
        actions = [
            {
                "_op_type": "index",
                "_index": self.index_name,
                "_id": str(doc.id),
                "_source": document_to_os_payload(doc),
            }
            for doc in documents
        ]

        try:
            _, errors = helpers.bulk(
                self.client,
                actions,
                raise_on_error=False,
                raise_on_exception=False,
                refresh=refresh,
            )
        except Exception as exc:
            logger.error(
                "Bulk indexing request failed",
                extra={"component": "opensearch", "event": "bulk_index_failed", "error_details": str(exc)},
            )
            for doc in documents:
                result.failed_items.append({"document_id": str(doc.id), "error": str(exc)})
                if session is not None:
                    DocumentRepository(session).mark_search_index_failed(doc.id, str(exc))
            return result

        failed_by_id: dict[str, str] = {}
        for err_entry in errors:
            op_info = err_entry.get("index") or err_entry.get("update") or next(iter(err_entry.values()), {})
            doc_id_str = str(op_info.get("_id", ""))
            err_msg = str(op_info.get("error", err_entry))
            if doc_id_str:
                failed_by_id[doc_id_str] = err_msg
            result.failed_items.append({"document_id": doc_id_str, "error": err_msg})

        for doc in documents:
            doc_id_str = str(doc.id)
            if doc_id_str in failed_by_id:
                if session is not None:
                    DocumentRepository(session).mark_search_index_failed(
                        doc.id, failed_by_id[doc_id_str]
                    )
            else:
                result.succeeded_ids.append(doc.id)

        if session is not None and result.succeeded_ids:
            DocumentRepository(session).mark_search_indexed(result.succeeded_ids)

        return result

    def reconcile_unindexed(
        self, session: Session, *, batch_size: int = 200, refresh: bool = True
    ) -> BulkIndexResult:
        """Retry indexing PostgreSQL documents where search_indexed is False."""
        repo = DocumentRepository(session)
        docs = repo.list_unindexed_documents(limit=batch_size)
        return self.bulk_index_documents(docs, session=session, refresh=refresh)

    def reindex_all_from_postgres(
        self,
        session: Session,
        *,
        recreate_index: bool = False,
        batch_size: int = 200,
        refresh: bool = True,
    ) -> BulkIndexResult:
        """Rebuild the OpenSearch index authoritatively from PostgreSQL records."""
        if recreate_index and self.client.indices.exists(index=self.index_name):
            self.client.indices.delete(index=self.index_name)
        self.ensure_index()

        repo = DocumentRepository(session)
        combined = BulkIndexResult()
        offset = 0
        while True:
            batch = repo.list_all_for_reindex(offset=offset, limit=batch_size)
            if not batch:
                break
            batch_res = self.bulk_index_documents(batch, session=session, refresh=refresh)
            combined.succeeded_ids.extend(batch_res.succeeded_ids)
            combined.failed_items.extend(batch_res.failed_items)
            if len(batch) < batch_size:
                break
            offset += batch_size

        return combined
