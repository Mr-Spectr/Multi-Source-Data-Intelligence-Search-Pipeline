"""Service orchestration for source registration, async job submission, and file uploads."""

from pathlib import Path
from typing import Any
import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.security import validate_external_url, validate_upload_file
from app.database.models import IngestionJob, Source
from app.database.repositories import IngestionJobRepository, SourceRepository
from app.messaging.publisher import RabbitMQPublisher, publish_pending_outbox_events
from app.schemas.source import SourceCreate

logger = get_logger(__name__)


class NotFoundError(LookupError):
    """Raised when a requested resource does not exist."""


class ConflictError(ValueError):
    """Raised on duplicate or conflicting resource state."""


class IngestionService:
    """Handles source management and asynchronous ingestion job submission."""

    def __init__(self, *, settings: Settings, publisher: RabbitMQPublisher) -> None:
        self.settings = settings
        self.publisher = publisher

    def register_source(self, session: Session, payload: SourceCreate) -> Source:
        repo = SourceRepository(session)
        if repo.get_by_name(payload.source_name):
            raise ConflictError(f"Source with name '{payload.source_name}' already exists")

        allow_private = bool(
            payload.configuration.get(
                "allow_private_networks", self.settings.allow_private_networks
            )
        )
        validated_url = payload.source_url
        if payload.source_type in {"website", "api"} and payload.source_url:
            validated_url = validate_external_url(
                payload.source_url,
                allow_private_networks=allow_private,
            )

        source = repo.create(
            source_name=payload.source_name,
            source_type=payload.source_type,
            source_url=validated_url,
            configuration=payload.configuration,
            is_active=payload.is_active,
        )
        session.commit()
        session.refresh(source)
        return source

    def _default_job_type(self, source: Source) -> str:
        if source.source_type == "website":
            mode = (source.configuration or {}).get("mode", "crawl")
            return "website_single" if mode == "single" else "website_crawl"
        return source.source_type

    def start_ingestion(
        self,
        session: Session,
        *,
        source_id: uuid.UUID,
        job_type: str | None = None,
        source_url: str | None = None,
        configuration: dict[str, Any] | None = None,
        file_path: str | None = None,
    ) -> IngestionJob:
        source_repo = SourceRepository(session)
        job_repo = IngestionJobRepository(session)

        source = source_repo.get_by_id(source_id)
        if source is None:
            raise NotFoundError(f"Source '{source_id}' not found")
        if not source.is_active:
            raise ConflictError(f"Source '{source_id}' is inactive")

        merged_cfg = {**(source.configuration or {}), **(configuration or {})}
        allow_private = bool(
            merged_cfg.get("allow_private_networks", self.settings.allow_private_networks)
        )
        if source_url and source.source_type in {"website", "api"}:
            source_url = validate_external_url(
                source_url,
                allow_private_networks=allow_private,
            )

        resolved_job_type = job_type or self._default_job_type(source)
        payload: dict[str, Any] = {"configuration": configuration or {}}
        if source_url:
            payload["source_url"] = source_url
        if file_path:
            payload["file_path"] = file_path

        job, _ = job_repo.create_job_with_outbox(
            source_id=source.id,
            job_type=resolved_job_type,
            payload=payload,
        )
        session.commit()

        # Publish via outbox; if RabbitMQ is temporarily unreachable, outbox retains pending event.
        try:
            publish_pending_outbox_events(session, self.publisher)
            session.commit()
        except Exception as exc:
            session.rollback()
            logger.warning(
                "Immediate outbox publish failed; job remains queued in outbox",
                extra={
                    "component": "ingestion_service",
                    "event": "outbox_defer",
                    "job_id": str(job.id),
                    "source_id": str(source.id),
                    "error_details": str(exc),
                },
            )

        session.refresh(job)
        return job

    def upload_and_start_ingestion(
        self,
        session: Session,
        *,
        filename: str | None,
        content: bytes,
        source_id: uuid.UUID | None = None,
        source_name: str | None = None,
    ) -> IngestionJob:
        safe_name = validate_upload_file(
            filename,
            len(content),
            max_size_bytes=self.settings.max_upload_size_bytes,
            allowed_extensions=self.settings.allowed_upload_extensions_set,
        )
        ext = Path(safe_name).suffix.lower()
        inferred_type = ext.lstrip(".")

        upload_dir = self.settings.upload_path
        upload_dir.mkdir(parents=True, exist_ok=True)
        stored_path = upload_dir / f"{uuid.uuid4()}_{safe_name}"
        stored_path.write_bytes(content)

        source_repo = SourceRepository(session)
        if source_id is not None:
            source = source_repo.get_by_id(source_id)
            if source is None:
                raise NotFoundError(f"Source '{source_id}' not found")
            if source.source_type != inferred_type:
                raise ConflictError(
                    f"Uploaded file type '{inferred_type}' does not match source type '{source.source_type}'"
                )
        else:
            resolved_name = source_name or f"upload-{inferred_type}-{uuid.uuid4().hex[:8]}"
            existing = source_repo.get_by_name(resolved_name)
            if existing is not None:
                source = existing
            else:
                source = source_repo.create(
                    source_name=resolved_name,
                    source_type=inferred_type,
                    source_url=f"file://{safe_name}",
                    configuration={"original_filename": safe_name},
                )
            session.commit()

        return self.start_ingestion(
            session,
            source_id=source.id,
            job_type=inferred_type,
            file_path=str(stored_path.resolve()),
        )
