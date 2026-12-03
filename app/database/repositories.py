"""Repository classes encapsulating database persistence and transactional operations."""

from typing import Any, Literal
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    Document,
    DocumentVersion,
    IngestionError,
    IngestionJob,
    OutboxEvent,
    Source,
    utc_now,
)


class SourceRepository:
    """CRUD operations for registered data sources."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        source_name: str,
        source_type: str,
        source_url: str | None = None,
        configuration: dict[str, Any] | None = None,
        is_active: bool = True,
    ) -> Source:
        source = Source(
            source_name=source_name,
            source_type=source_type,
            source_url=source_url,
            configuration=configuration or {},
            is_active=is_active,
        )
        self.session.add(source)
        self.session.flush()
        return source

    def get_by_id(self, source_id: uuid.UUID) -> Source | None:
        return self.session.get(Source, source_id)

    def get_by_name(self, source_name: str) -> Source | None:
        stmt = select(Source).where(Source.source_name == source_name)
        return self.session.scalar(stmt)

    def list_sources(
        self,
        *,
        source_type: str | None = None,
        is_active: bool | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Source], int]:
        stmt = select(Source)
        count_stmt = select(func.count(Source.id))

        if source_type is not None:
            stmt = stmt.where(Source.source_type == source_type)
            count_stmt = count_stmt.where(Source.source_type == source_type)
        if is_active is not None:
            stmt = stmt.where(Source.is_active == is_active)
            count_stmt = count_stmt.where(Source.is_active == is_active)

        total = self.session.scalar(count_stmt) or 0
        items = list(
            self.session.scalars(
                stmt.order_by(Source.created_at.desc()).offset(offset).limit(limit)
            )
        )
        return items, total

    def update(self, source: Source, **fields: Any) -> Source:
        for key, value in fields.items():
            if hasattr(source, key):
                setattr(source, key, value)
        source.updated_at = utc_now()
        self.session.flush()
        return source

    def delete(self, source: Source) -> None:
        self.session.delete(source)
        self.session.flush()


class IngestionJobRepository:
    """Persistence for ingestion jobs, error logs, and transactional outbox entries."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_job_with_outbox(
        self,
        *,
        source_id: uuid.UUID,
        job_type: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[IngestionJob, OutboxEvent]:
        job = IngestionJob(
            source_id=source_id,
            status="pending",
            job_type=job_type,
            statistics={},
        )
        self.session.add(job)
        self.session.flush()

        outbox_payload = {
            "job_id": str(job.id),
            "source_id": str(source_id),
            "job_type": job_type,
            **(payload or {}),
        }
        event = OutboxEvent(
            aggregate_type="ingestion_job",
            aggregate_id=job.id,
            event_type="ingestion.job.requested",
            payload=outbox_payload,
            status="pending",
        )
        self.session.add(event)
        self.session.flush()
        return job, event

    def get_by_id(self, job_id: uuid.UUID) -> IngestionJob | None:
        return self.session.get(IngestionJob, job_id)

    def list_jobs(
        self,
        *,
        source_id: uuid.UUID | None = None,
        status: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[IngestionJob], int]:
        stmt = select(IngestionJob)
        count_stmt = select(func.count(IngestionJob.id))

        if source_id is not None:
            stmt = stmt.where(IngestionJob.source_id == source_id)
            count_stmt = count_stmt.where(IngestionJob.source_id == source_id)
        if status is not None:
            stmt = stmt.where(IngestionJob.status == status)
            count_stmt = count_stmt.where(IngestionJob.status == status)

        total = self.session.scalar(count_stmt) or 0
        items = list(
            self.session.scalars(
                stmt.order_by(IngestionJob.created_at.desc()).offset(offset).limit(limit)
            )
        )
        return items, total

    def mark_queued(self, job: IngestionJob) -> IngestionJob:
        job.status = "queued"
        self.session.flush()
        return job

    def mark_running(self, job: IngestionJob) -> IngestionJob:
        job.status = "running"
        if job.started_at is None:
            job.started_at = utc_now()
        self.session.flush()
        return job

    def update_statistics(
        self,
        job: IngestionJob,
        *,
        total_records: int | None = None,
        processed_records: int | None = None,
        inserted_records: int | None = None,
        updated_records: int | None = None,
        skipped_records: int | None = None,
        failed_records: int | None = None,
        statistics: dict[str, Any] | None = None,
    ) -> IngestionJob:
        if total_records is not None:
            job.total_records = total_records
        if processed_records is not None:
            job.processed_records = processed_records
        if inserted_records is not None:
            job.inserted_records = inserted_records
        if updated_records is not None:
            job.updated_records = updated_records
        if skipped_records is not None:
            job.skipped_records = skipped_records
        if failed_records is not None:
            job.failed_records = failed_records
        if statistics is not None:
            job.statistics = {**(job.statistics or {}), **statistics}
        self.session.flush()
        return job

    def mark_completed(
        self,
        job: IngestionJob,
        *,
        with_errors: bool = False,
        error_message: str | None = None,
    ) -> IngestionJob:
        job.status = "completed_with_errors" if with_errors else "completed"
        job.completed_at = utc_now()
        if error_message:
            job.error_message = error_message
        self.session.flush()
        return job

    def mark_failed(self, job: IngestionJob, error_message: str) -> IngestionJob:
        job.status = "failed"
        job.error_message = error_message
        job.completed_at = utc_now()
        self.session.flush()
        return job

    def record_error(
        self,
        *,
        job_id: uuid.UUID,
        error_type: str,
        error_message: str,
        document_reference: str | None = None,
    ) -> IngestionError:
        err = IngestionError(
            job_id=job_id,
            document_reference=document_reference,
            error_type=error_type,
            error_message=error_message,
        )
        self.session.add(err)
        self.session.flush()
        return err

    def list_errors(self, job_id: uuid.UUID) -> list[IngestionError]:
        stmt = (
            select(IngestionError)
            .where(IngestionError.job_id == job_id)
            .order_by(IngestionError.created_at.asc())
        )
        return list(self.session.scalars(stmt))


class DocumentRepository:
    """Persistence, deduplication, versioning, and OpenSearch sync state for documents."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, document_id: uuid.UUID) -> Document | None:
        return self.session.get(Document, document_id)

    def get_by_source_and_url(
        self, source_id: uuid.UUID, source_url: str
    ) -> Document | None:
        stmt = select(Document).where(
            Document.source_id == source_id,
            Document.source_url == source_url,
        )
        return self.session.scalar(stmt)

    def get_by_source_and_hash(
        self, source_id: uuid.UUID, content_hash: str
    ) -> Document | None:
        stmt = select(Document).where(
            Document.source_id == source_id,
            Document.content_hash == content_hash,
        )
        return self.session.scalar(stmt)

    def upsert_document(
        self,
        *,
        document_id: uuid.UUID | None = None,
        source_id: uuid.UUID,
        source_type: str,
        source_url: str | None,
        title: str | None,
        content: str,
        raw_content: str | None,
        content_hash: str,
        content_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[Document, Literal["inserted", "updated", "skipped"]]:
        """Insert or update document idempotently and track version history."""
        existing: Document | None = None
        if source_url:
            existing = self.get_by_source_and_url(source_id, source_url)
        if existing is None:
            existing = self.get_by_source_and_hash(source_id, content_hash)

        if existing is not None:
            if existing.content_hash == content_hash:
                return existing, "skipped"

            # Content changed: update record and append a new version snapshot.
            current_max_version = (
                self.session.scalar(
                    select(func.max(DocumentVersion.version_number)).where(
                        DocumentVersion.document_id == existing.id
                    )
                )
                or 0
            )
            existing.title = title
            existing.content = content
            existing.raw_content = raw_content
            existing.content_hash = content_hash
            existing.content_type = content_type
            existing.doc_metadata = metadata or {}
            existing.search_indexed = False
            existing.search_index_error = None
            existing.updated_at = utc_now()

            version = DocumentVersion(
                document_id=existing.id,
                version_number=current_max_version + 1,
                content_hash=content_hash,
                content=content,
            )
            self.session.add(version)
            self.session.flush()
            return existing, "updated"

        doc = Document(
            id=document_id or uuid.uuid4(),
            source_id=source_id,
            source_type=source_type,
            source_url=source_url,
            title=title,
            content=content,
            raw_content=raw_content,
            content_hash=content_hash,
            content_type=content_type,
            doc_metadata=metadata or {},
            search_indexed=False,
        )
        self.session.add(doc)
        self.session.flush()

        initial_version = DocumentVersion(
            document_id=doc.id,
            version_number=1,
            content_hash=content_hash,
            content=content,
        )
        self.session.add(initial_version)
        self.session.flush()
        return doc, "inserted"

    def list_documents(
        self,
        *,
        source_id: uuid.UUID | None = None,
        source_type: str | None = None,
        content_type: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Document], int]:
        stmt = select(Document)
        count_stmt = select(func.count(Document.id))

        if source_id is not None:
            stmt = stmt.where(Document.source_id == source_id)
            count_stmt = count_stmt.where(Document.source_id == source_id)
        if source_type is not None:
            stmt = stmt.where(Document.source_type == source_type)
            count_stmt = count_stmt.where(Document.source_type == source_type)
        if content_type is not None:
            stmt = stmt.where(Document.content_type == content_type)
            count_stmt = count_stmt.where(Document.content_type == content_type)

        total = self.session.scalar(count_stmt) or 0
        items = list(
            self.session.scalars(
                stmt.order_by(Document.created_at.desc()).offset(offset).limit(limit)
            )
        )
        return items, total

    def get_versions(self, document_id: uuid.UUID) -> list[DocumentVersion]:
        stmt = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_number.asc())
        )
        return list(self.session.scalars(stmt))

    def mark_search_indexed(self, document_ids: list[uuid.UUID]) -> None:
        if not document_ids:
            return
        docs = self.session.scalars(select(Document).where(Document.id.in_(document_ids)))
        for doc in docs:
            doc.search_indexed = True
            doc.search_index_error = None
        self.session.flush()

    def mark_search_index_failed(self, document_id: uuid.UUID, error_message: str) -> None:
        doc = self.get_by_id(document_id)
        if doc is not None:
            doc.search_indexed = False
            doc.search_index_error = error_message
            self.session.flush()

    def list_unindexed_documents(self, *, limit: int = 200) -> list[Document]:
        stmt = (
            select(Document)
            .where(Document.search_indexed.is_(False))
            .order_by(Document.updated_at.asc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def list_all_for_reindex(self, *, offset: int = 0, limit: int = 500) -> list[Document]:
        stmt = select(Document).order_by(Document.created_at.asc()).offset(offset).limit(limit)
        return list(self.session.scalars(stmt))

    def delete(self, document: Document) -> None:
        self.session.delete(document)
        self.session.flush()


class OutboxRepository:
    """Manage transactional outbox events for reliable RabbitMQ delivery."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def fetch_pending(self, *, limit: int = 50) -> list[OutboxEvent]:
        stmt = (
            select(OutboxEvent)
            .where(OutboxEvent.status == "pending")
            .order_by(OutboxEvent.created_at.asc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def mark_published(self, event: OutboxEvent) -> OutboxEvent:
        event.status = "published"
        event.published_at = utc_now()
        event.last_error = None
        self.session.flush()
        return event

    def mark_failed(self, event: OutboxEvent, error_message: str, *, max_retries: int = 5) -> OutboxEvent:
        event.retry_count += 1
        event.last_error = error_message
        if event.retry_count >= max_retries:
            event.status = "failed"
        self.session.flush()
        return event
