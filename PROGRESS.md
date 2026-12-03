# Project Progress Checklist

Tracking phase-by-phase implementation and verification against `PROJECT_SPEC.md`.

## Phase 1: Project Initialization
- [x] Inspect repository & environment
- [x] Create modular repository directory structure
- [x] Set up Python virtual environment (`.venv`) and `requirements.txt`
- [x] Create `.env.example` and `.gitignore`
- [x] Implement `app/core/config.py` (Pydantic settings)
- [x] Implement `app/core/logging.py` (structured JSON logging)
- [x] Implement `app/core/security.py` (URL validation, SSRF/private IP blocking, upload checks)
- [x] Implement `app/main.py` and `GET /health`
- [x] Write and pass Phase 1 tests (config, logging, security, health endpoint)

## Phase 2: PostgreSQL & Alembic
- [x] Implement `app/database/session.py` (engine, session factory, transaction helpers)
- [x] Implement `app/database/models.py` (`sources`, `ingestion_jobs`, `documents`, `document_versions`, `ingestion_errors`, `outbox_events`)
- [x] Implement `app/database/repositories.py` (CRUD, versioning, outbox, error recording)
- [x] Configure Alembic (`alembic.ini`, `migrations/env.py`, initial migration)
- [x] Write and pass Phase 2 database & migration verification tests

## Phase 3: Website Ingestion
- [x] Implement `app/connectors/base.py` and standardized internal document schema
- [x] Implement `app/connectors/web/beautifulsoup_scraper.py` (single-page scraping)
- [x] Implement `app/connectors/web/scrapy_crawler/` (spider, pipelines, settings, depth/page limits, robots.txt, domain restriction, URL deduplication)
- [x] Write and pass Phase 3 unit & local-server integration tests

## Phase 4: REST API Ingestion
- [x] Implement `app/connectors/api/rest_connector.py` (GET, headers, query params, bearer/API-key auth, pagination, timeouts, rate-limit handling, bounded retries + exponential backoff)
- [x] Write and pass Phase 4 REST API connector tests

## Phase 5: PDF, CSV & JSON Ingestion
- [x] Implement `app/connectors/pdf/pdf_parser.py` (PyMuPDF/pypdf page-by-page extraction, metadata, empty/malformed handling)
- [x] Implement `app/connectors/csv/csv_parser.py` (Pandas, normalized columns, missing values, types, encodings, delimiters)
- [x] Implement `app/connectors/json/json_parser.py` (nested objects, arrays, flattening, raw preservation, malformed handling)
- [x] Write and pass Phase 5 file connector tests

## Phase 6: Data Processing Pipeline
- [x] Implement `app/processing/cleaner.py`
- [x] Implement `app/processing/normalizer.py` (including regex utilities)
- [x] Implement `app/processing/validator.py`
- [x] Implement `app/processing/deduplicator.py` (URL & SHA-256 content hash, update/version detection)
- [x] Implement `app/processing/pipeline.py`
- [x] Write and pass Phase 6 processing pipeline tests

## Phase 7: OpenSearch Integration
- [x] Implement `app/search/opensearch_client.py`
- [x] Implement `app/search/index_manager.py` (`data_intelligence_documents` mappings, bulk indexing, partial failure recovery, re-indexing from PostgreSQL)
- [x] Implement `app/search/search_service.py` (full-text, filters, pagination, sorting, highlighting)
- [x] Write and pass Phase 7 OpenSearch tests

## Phase 8: RabbitMQ & Background Workers
- [x] Implement `app/messaging/rabbitmq.py` (connection, durable queues, exchanges, DLQ)
- [x] Implement `app/messaging/publisher.py` (persistent publish, outbox integration)
- [x] Implement `app/messaging/consumer.py` (manual ack/nack, retry policy, DLQ routing)
- [x] Implement `app/workers/ingestion_worker.py` (connector dispatch, pipeline, Postgres + OpenSearch sync, job stats & failure tracking)
- [x] Write and pass Phase 8 RabbitMQ & worker tests

## Phase 9: FastAPI Integration
- [x] Implement `app/schemas/{source,document,ingestion,search}.py`
- [x] Implement `app/services/{ingestion_service,document_service}.py`
- [x] Implement `app/api/dependencies.py`
- [x] Implement `app/api/routes/{sources,ingestion,documents,search}.py`
- [x] Write and pass Phase 9 FastAPI endpoint tests

## Phase 10: End-to-End Integration
- [x] Wire all 5 ingestion flows end-to-end (Source -> Job -> RabbitMQ -> Worker -> Processing -> PostgreSQL -> OpenSearch -> Search API)
- [x] Write and pass Phase 10 E2E integration tests

## Phase 11: Docker & Compose
- [x] Create `Dockerfile`
- [x] Create `docker-compose.yml` (FastAPI, PostgreSQL, RabbitMQ, OpenSearch, Worker, volumes, healthchecks)
- [x] Validate compose configuration syntax & structure (Note: live `docker compose up --build` not executed because Docker is not installed on this host)

## Phase 12: Testing, Sample Data & Documentation
- [x] Create `sample_data/` fixtures and `scripts/` utilities (e.g., reindex / outbox relay / acceptance runner)
- [x] Complete `tests/unit`, `tests/integration`, `tests/e2e` and verify full pytest suite passes
- [x] Write `README.md` with architecture diagram, setup, API examples, and honest test/environment status
- [ ] Execute Final Acceptance Test workflow against live Docker Compose daemons (blocked on missing local Docker/PostgreSQL/RabbitMQ/OpenSearch; equivalent E2E workflow verified via `tests/e2e/test_phase10_end_to_end.py` using local HTTP server + SQLite + protocol fakes)
