"""Deterministic hashing, stable UUIDs, and in-batch/DB deduplication."""

import uuid

from app.connectors.base import StandardDocument, compute_content_hash
from app.processing.normalizer import normalize_url

_DOC_UUID_NAMESPACE = uuid.UUID("7f18b2d4-3f9a-4e20-b6f4-21f1c6e809a1")


def stable_document_id(
    *, source_id: uuid.UUID, source_url: str | None, content_hash: str
) -> uuid.UUID:
    """Generate deterministic UUIDv5 based on source identity and URL or content hash."""
    key_part = normalize_url(source_url) or content_hash
    return uuid.uuid5(_DOC_UUID_NAMESPACE, f"{source_id}:{key_part}")


class DocumentDeduplicator:
    """Detect and filter duplicate documents within an ingestion batch."""

    def __init__(self) -> None:
        self._seen_urls: set[str] = set()
        self._seen_hashes: set[str] = set()

    def is_duplicate(self, doc: StandardDocument) -> bool:
        norm_url = normalize_url(doc.source_url)
        url_key = f"{doc.source_id}:{norm_url}" if norm_url else None
        hash_key = f"{doc.source_id}:{doc.content_hash}"

        if url_key and url_key in self._seen_urls:
            return True
        if hash_key in self._seen_hashes:
            return True
        return False

    def register(self, doc: StandardDocument) -> None:
        norm_url = normalize_url(doc.source_url)
        if norm_url:
            self._seen_urls.add(f"{doc.source_id}:{norm_url}")
        self._seen_hashes.add(f"{doc.source_id}:{doc.content_hash}")

    def deduplicate_batch(
        self, documents: list[StandardDocument]
    ) -> tuple[list[StandardDocument], int]:
        """Return unique documents in order plus count of intra-batch duplicates skipped."""
        unique: list[StandardDocument] = []
        duplicates = 0
        for doc in documents:
            content_hash = compute_content_hash(doc.content)
            doc_id = stable_document_id(
                source_id=doc.source_id,
                source_url=doc.source_url,
                content_hash=content_hash,
            )
            prepared = doc.model_copy(
                update={"document_id": doc_id, "content_hash": content_hash}
            )
            if self.is_duplicate(prepared):
                duplicates += 1
                continue
            self.register(prepared)
            unique.append(prepared)
        return unique, duplicates
