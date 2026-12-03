"""Background ingestion worker executing connectors, pipeline, PostgreSQL, and OpenSearch."""

import time
from typing import Any, Callable
import uuid

import httpx
from opensearchpy import OpenSearch
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.api.rest_connector import RestApiConnector
from app.connectors.base import BaseConnector, ConnectorResult
from app.connectors.csv.csv_parser import CSVParserConnector
from app.connectors.json.json_parser import JSONParserConnector
from app.connectors.pdf.pdf_parser import PDFParserConnector
from app.connectors.web.beautifulsoup_scraper import SinglePageScraper
from app.connectors.web.scrapy_crawler.runner import ScrapyCrawlerConnector
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger, log_context
from app.database.models import Document, IngestionJob, Source
from app.database.repositories import DocumentRepository, IngestionJobRepository, SourceRepository
from app.database.session import get_session_factory, session_scope
from app.messaging.consumer import NonRetryableMessageError, RabbitMQConsumer
from app.messaging.publisher import RabbitMQPublisher, publish_pending_outbox_events
from app.processing.pipeline import DataProcessingPipeline
from app.search.index_manager import OpenSearchIndexManager
from app.search.opensearch_client import create_opensearch_client

logger = get_logger(__name__)


class IngestionWorker:
    """Executes asynchronous ingestion jobs from start to PostgreSQL and OpenSearch."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session] | None = None,
        opensearch_client: OpenSearch | None = None,
        settings: Settings | None = None,
        api_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory or get_session_factory()
        self.opensearch_client = opensearch_client or create_opensearch_client(self.settings)
        self.index_manager = OpenSearchIndexManager(
            self.opensearch_client, index_name=self.settings.opensearch_index_name
        )
        self.pipeline = DataProcessingPipeline()
        self.api_transport = api_transport

    def _build_connector(
        self,
        *,
        source: Source,
        job: IngestionJob,
        payload: dict[str, Any],
    ) -> BaseConnector:
        cfg = {**(source.configuration or {}), **(payload.get("configuration") or {})}
        allow_private = bool(
            cfg.get("allow_private_networks", self.settings.allow_private_networks)
        )
        target_url = payload.get("source_url") or source.source_url

        if source.source_type == "website":
            if not target_url:
                raise NonRetryableMessageError("Website source requires source_url")
            if job.job_type == "website_crawl":
                return ScrapyCrawlerConnector(
                    start_url=target_url,
                    source_id=source.id,
                    source_name=source.source_name,
                    allowed_domain=cfg.get("allowed_domain"),
                    max_pages=int(cfg.get("max_pages", 25)),
                    max_depth=int(cfg.get("max_depth", 2)),
                    concurrent_requests=int(cfg.get("concurrent_requests", 4)),
                    download_delay=float(cfg.get("download_delay", 0.1)),
                    obey_robots=bool(cfg.get("obey_robots", True)),
                    allow_private_networks=allow_private,
                )
            return SinglePageScraper(
                url=target_url,
                source_id=source.id,
                source_name=source.source_name,
                timeout_seconds=int(cfg.get("timeout_seconds", self.settings.request_timeout_seconds)),
                allow_private_networks=allow_private,
                headers=cfg.get("headers"),
            )

        if source.source_type == "api":
            if not target_url:
                raise NonRetryableMessageError("API source requires source_url")
            return RestApiConnector(
                url=target_url,
                source_id=source.id,
                source_name=source.source_name,
                headers=cfg.get("headers"),
                params=cfg.get("params"),
                auth_type=cfg.get("auth_type", "none"),
                auth_env_var=cfg.get("auth_env_var"),
                api_key_header=cfg.get("api_key_header", "X-API-Key"),
                api_key_in=cfg.get("api_key_in", "header"),
                api_key_query_param=cfg.get("api_key_query_param", "api_key"),
                items_path=cfg.get("items_path"),
                title_field=cfg.get("title_field", "title"),
                content_field=cfg.get("content_field"),
                id_field=cfg.get("id_field", "id"),
                pagination_type=cfg.get("pagination_type", "none"),
                page_param=cfg.get("page_param", "page"),
                page_size_param=cfg.get("page_size_param", "per_page"),
                page_size=int(cfg.get("page_size", 50)),
                offset_param=cfg.get("offset_param", "offset"),
                limit_param=cfg.get("limit_param", "limit"),
                cursor_param=cfg.get("cursor_param", "cursor"),
                next_cursor_path=cfg.get("next_cursor_path", "next_cursor"),
                next_url_path=cfg.get("next_url_path", "next"),
                max_pages=int(cfg.get("max_pages", 10)),
                timeout_seconds=int(cfg.get("timeout_seconds", self.settings.request_timeout_seconds)),
                max_retries=int(cfg.get("max_retries", self.settings.max_retries)),
                allow_private_networks=allow_private,
                transport=self.api_transport,
            )

        file_path = payload.get("file_path") or cfg.get("file_path")
        if not file_path:
            raise NonRetryableMessageError(
                f"File source '{source.source_type}' requires file_path in job payload"
            )

        if source.source_type == "pdf":
            return PDFParserConnector(
                file_path=file_path,
                source_id=source.id,
                source_name=source.source_name,
                title_override=cfg.get("title_override"),
            )
        if source.source_type == "csv":
            return CSVParserConnector(
                file_path=file_path,
                source_id=source.id,
                source_name=source.source_name,
                encoding=cfg.get("encoding", "utf-8"),
                delimiter=cfg.get("delimiter", ","),
                title_column=cfg.get("title_column"),
                content_columns=cfg.get("content_columns"),
            )
        if source.source_type == "json":
            return JSONParserConnector(
                file_path=file_path,
                source_id=source.id,
                source_name=source.source_name,
                items_path=cfg.get("items_path"),
                title_field=cfg.get("title_field", "title"),
                encoding=cfg.get("encoding", "utf-8"),
            )

        raise NonRetryableMessageError(f"Unsupported source_type '{source.source_type}'")

    def process_job_message(self, payload: dict[str, Any]) -> None:
        """Process one ingestion job message idempotently."""
        raw_job_id = payload.get("job_id")
        if not raw_job_id:
            raise NonRetryableMessageError("Missing required field 'job_id' in message payload")
        try:
            job_id = uuid.UUID(str(raw_job_id))
        except ValueError as exc:
            raise NonRetryableMessageError(f"Invalid job_id '{raw_job_id}'") from exc

        start_ts = time.monotonic()

        with session_scope(self.session_factory) as session:
            job_repo = IngestionJobRepository(session)
            source_repo = SourceRepository(session)
            doc_repo = DocumentRepository(session)

            job = job_repo.get_by_id(job_id)
            if job is None:
                raise NonRetryableMessageError(f"IngestionJob {job_id} does not exist")

            # Idempotent consumer: ignore already finished jobs on redelivery
            if job.status in {"completed", "completed_with_errors"}:
                logger.info(
                    "Skipping already completed ingestion job",
                    extra={"component": "ingestion_worker", "event": "job_already_completed", "job_id": str(job_id)},
                )
                return

            source = source_repo.get_by_id(job.source_id)
            if source is None:
                job_repo.mark_failed(job, f"Source {job.source_id} not found")
                raise NonRetryableMessageError(f"Source {job.source_id} not found")

            with log_context(job_id=str(job.id), source_id=str(source.id), component="ingestion_worker"):
                job_repo.mark_running(job)
                logger.info("Started executing ingestion job", extra={"event": "job_started"})

                try:
                    connector = self._build_connector(source=source, job=job, payload=payload)
                    connector_result: ConnectorResult = connector.extract()
                except NonRetryableMessageError:
                    job_repo.mark_failed(job, "Invalid job configuration")
                    raise
                except Exception as exc:
                    job_repo.mark_failed(job, str(exc))
                    raise

                pipeline_result = self.pipeline.process_batch(connector_result.documents)

                all_errors = [*connector_result.errors, *pipeline_result.errors]
                for err in all_errors:
                    job_repo.record_error(
                        job_id=job.id,
                        error_type=err.error_type,
                        error_message=err.error_message,
                        document_reference=err.document_reference,
                    )

                inserted = 0
                updated = 0
                skipped = pipeline_result.duplicate_count
                docs_to_index: list[Document] = []

                for std_doc in pipeline_result.documents:
                    orm_doc, action = doc_repo.upsert_document(
                        document_id=std_doc.document_id,
                        source_id=std_doc.source_id,
                        source_type=std_doc.source_type,
                        source_url=std_doc.source_url,
                        title=std_doc.title,
                        content=std_doc.content,
                        raw_content=std_doc.raw_content,
                        content_hash=std_doc.content_hash,
                        content_type=std_doc.content_type,
                        metadata=std_doc.metadata,
                    )
                    if action == "inserted":
                        inserted += 1
                        docs_to_index.append(orm_doc)
                    elif action == "updated":
                        updated += 1
                        docs_to_index.append(orm_doc)
                    else:
                        skipped += 1

                # Persist PostgreSQL truth first; then synchronize to OpenSearch safely.
                session.flush()

                os_failed_count = 0
                if docs_to_index:
                    bulk_res = self.index_manager.bulk_index_documents(
                        docs_to_index, session=session, refresh=True
                    )
                    for fail in bulk_res.failed_items:
                        os_failed_count += 1
                        job_repo.record_error(
                            job_id=job.id,
                            error_type="OpenSearchIndexError",
                            error_message=fail.get("error", "OpenSearch bulk error"),
                            document_reference=fail.get("document_id"),
                        )

                duration = round(time.monotonic() - start_ts, 4)
                failed_total = len(all_errors) + os_failed_count
                total_records = len(connector_result.documents) + len(connector_result.errors)
                processed_records = len(pipeline_result.documents) + pipeline_result.duplicate_count

                stats_payload = {
                    **connector_result.stats,
                    "records_extracted": len(connector_result.documents),
                    "duplicate_records": skipped,
                    "opensearch_indexed": len(docs_to_index) - os_failed_count,
                    "opensearch_failed": os_failed_count,
                    "processing_duration_seconds": duration,
                }
                job_repo.update_statistics(
                    job,
                    total_records=total_records,
                    processed_records=processed_records,
                    inserted_records=inserted,
                    updated_records=updated,
                    skipped_records=skipped,
                    failed_records=failed_total,
                    statistics=stats_payload,
                )

                if total_records == 0 and failed_total > 0:
                    err_summary = "; ".join(e.error_message for e in all_errors[:3])
                    job_repo.mark_failed(job, err_summary or "Extraction failed")
                else:
                    job_repo.mark_completed(
                        job,
                        with_errors=failed_total > 0,
                        error_message=(
                            f"{failed_total} error(s) encountered during ingestion"
                            if failed_total > 0
                            else None
                        ),
                    )

                logger.info(
                    "Finished ingestion job",
                    extra={
                        "event": "job_finished",
                        "status": job.status,
                        "inserted": inserted,
                        "updated": updated,
                        "skipped": skipped,
                        "failed": failed_total,
                        "duration_seconds": duration,
                    },
                )


def run_worker_forever(
    *,
    settings: Settings | None = None,
    connection_factory: Callable[[], Any] | None = None,
) -> None:
    """Entrypoint for the background worker process."""
    cfg = settings or get_settings()
    configure_logging(level=cfg.log_level, log_format=cfg.log_format)

    worker = IngestionWorker(settings=cfg)
    publisher = RabbitMQPublisher(settings=cfg, connection_factory=connection_factory)

    # Flush any pending outbox events before entering the RabbitMQ consume loop
    try:
        with session_scope(worker.session_factory) as session:
            publish_pending_outbox_events(session, publisher)
    except Exception as exc:
        logger.warning(
            "Initial outbox relay check failed",
            extra={"component": "ingestion_worker", "event": "outbox_startup_warn", "error_details": str(exc)},
        )

    consumer = RabbitMQConsumer(
        handler=worker.process_job_message,
        settings=cfg,
        connection_factory=connection_factory,
    )
    consumer.consume_forever()


if __name__ == "__main__":
    run_worker_forever()
