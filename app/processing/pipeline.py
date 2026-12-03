"""End-to-end reusable data processing pipeline."""

from dataclasses import dataclass, field

from app.connectors.base import ConnectorErrorRecord, StandardDocument, compute_content_hash
from app.processing.cleaner import TextCleaner
from app.processing.deduplicator import DocumentDeduplicator, stable_document_id
from app.processing.normalizer import DocumentNormalizer
from app.processing.validator import DocumentValidator


@dataclass
class PipelineResult:
    """Output of DataProcessingPipeline across a batch of raw documents."""

    documents: list[StandardDocument] = field(default_factory=list)
    errors: list[ConnectorErrorRecord] = field(default_factory=list)
    duplicate_count: int = 0


class DataProcessingPipeline:
    """Clean, normalize, hash, validate, and deduplicate StandardDocuments."""

    def __init__(
        self,
        *,
        cleaner: TextCleaner | None = None,
        normalizer: DocumentNormalizer | None = None,
        validator: DocumentValidator | None = None,
    ) -> None:
        self.cleaner = cleaner or TextCleaner()
        self.normalizer = normalizer or DocumentNormalizer()
        self.validator = validator or DocumentValidator()

    def process_document(self, doc: StandardDocument) -> StandardDocument:
        """Clean, normalize, hash, and assign deterministic UUID to a single document."""
        raw_preserved = doc.raw_content if doc.raw_content is not None else doc.content
        cleaned_content = self.cleaner.clean(doc.content)
        cleaned_title = self.cleaner.clean(doc.title) if doc.title else None

        updated = doc.model_copy(
            update={
                "title": cleaned_title or None,
                "content": cleaned_content,
                "raw_content": raw_preserved,
            }
        )
        normalized = self.normalizer.normalize(updated)
        content_hash = compute_content_hash(normalized.content)
        doc_id = stable_document_id(
            source_id=normalized.source_id,
            source_url=normalized.source_url,
            content_hash=content_hash,
        )
        return normalized.model_copy(
            update={"document_id": doc_id, "content_hash": content_hash}
        )

    def process_batch(self, documents: list[StandardDocument]) -> PipelineResult:
        """Process a batch of StandardDocuments, filtering invalid and duplicate records."""
        result = PipelineResult()
        deduplicator = DocumentDeduplicator()

        for doc in documents:
            processed = self.process_document(doc)
            errors = self.validator.validate(processed)
            if errors:
                result.errors.append(
                    ConnectorErrorRecord(
                        error_type="DocumentValidationError",
                        error_message="; ".join(errors),
                        document_reference=processed.source_url or str(processed.document_id),
                    )
                )
                continue

            if deduplicator.is_duplicate(processed):
                result.duplicate_count += 1
                continue

            deduplicator.register(processed)
            result.documents.append(processed)

        return result
