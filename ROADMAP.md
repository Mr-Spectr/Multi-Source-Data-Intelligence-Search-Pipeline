# Implementation Roadmap — Multi-Source Data Intelligence & Search Pipeline

This roadmap follows the 12 implementation phases defined in `PROJECT_SPEC.md`, executing incrementally with tests and verification at each phase boundary.

## Phase Overview

| Phase | Name | Key Deliverables | Verification Gate |
|---|---|---|---|
| 1 | Project Initialization | Repository structure, `.venv`, `requirements.txt`, `.env.example`, `.gitignore`, `app/core/config.py`, `app/core/logging.py`, `app/core/security.py`, `app/main.py`, `GET /health` | App starts, `GET /health` returns 200, config & logging tests pass |
| 2 | PostgreSQL & Alembic | `app/database/models.py`, `session.py`, `repositories.py`, `alembic.ini`, `migrations/`, transactional outbox support | Migrations verified, SQLAlchemy models & repository CRUD/rollback tests pass |
| 3 | Website Ingestion | `app/connectors/base.py`, `app/connectors/web/beautifulsoup_scraper.py`, `app/connectors/web/scrapy_crawler/` (spider, pipelines, settings) | Single-page & multi-page crawling, URL validation, SSRF checks, depth/limit/dedup tests pass |
| 4 | REST API Ingestion | `app/connectors/api/rest_connector.py` (GET, headers, auth, pagination, timeouts, rate-limit, bounded retries/backoff) | Public/mocked API ingestion, pagination, auth, error/retry tests pass |
| 5 | PDF, CSV & JSON Ingestion | `app/connectors/pdf/pdf_parser.py`, `csv/csv_parser.py`, `json/json_parser.py` | Valid, empty, malformed, encoding, nested JSON & page-level PDF tests pass |
| 6 | Data Processing Pipeline | `app/processing/cleaner.py`, `normalizer.py`, `validator.py`, `deduplicator.py`, `pipeline.py` (regex, hashing, versioning) | Cleaning, normalization, regex, validation, hash & URL deduplication tests pass |
| 7 | OpenSearch Integration | `app/search/opensearch_client.py`, `index_manager.py`, `search_service.py` | Index mappings, CRUD, bulk indexing, partial failure handling, search/filter/highlight/reindex tests pass |
| 8 | RabbitMQ & Workers | `app/messaging/rabbitmq.py`, `publisher.py`, `consumer.py`, `app/workers/ingestion_worker.py`, DLQ & outbox relay | Durable queue topology, manual ack/nack, retry/DLQ, idempotent worker & stats tests pass |
| 9 | FastAPI Integration | `app/schemas/*`, `app/services/*`, `app/api/dependencies.py`, `app/api/routes/{sources,ingestion,documents,search}.py` | All `/api/v1` endpoints, 202 Accepted async jobs, uploads, pagination, validation tests pass |
| 10 | End-to-End Integration | Full pipeline wiring across API -> DB/Outbox -> RabbitMQ -> Worker -> Connectors -> Processing -> DB -> OpenSearch -> Search | E2E tests for all 5 source types pass |
| 11 | Docker & Compose | `Dockerfile`, `docker-compose.yml` (FastAPI, PostgreSQL, RabbitMQ, OpenSearch, Worker), healthchecks, volumes | Compose config & service startup / persistence verification |
| 12 | Testing & Documentation | Complete `tests/{unit,integration,e2e}`, `sample_data/`, `scripts/`, `README.md` with architecture & API examples | Full pytest suite passes, Final Acceptance Test checklist verified |

## Environment Note (Observed During Initial Inspection)
- Python 3.12.6 and `pip` are available locally.
- Docker, PostgreSQL, RabbitMQ, and OpenSearch are **not** installed locally on this Windows host at project start.
- All Python modules, schemas, migrations, connector logic, pipeline stages, FastAPI routes, OpenSearch/RabbitMQ clients, and worker logic will be implemented cleanly for real PostgreSQL, RabbitMQ, and OpenSearch targets, and verified via deterministic unit/integration/E2E tests using local HTTP servers and protocol/client test doubles where external daemons are absent. Any live-daemon acceptance steps requiring Docker/Postgres/RabbitMQ/OpenSearch will be explicitly tracked and reported if those runtimes remain unavailable.
