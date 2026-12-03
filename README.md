# Multi-Source Data Intelligence & Search Pipeline

An end-to-end Python data engineering and backend platform that ingests heterogeneous data from **websites**, **REST APIs**, **PDF documents**, **CSV files**, and **JSON files**, normalizes and deduplicates records through a shared processing pipeline, stores authoritative state and version history in **PostgreSQL**, indexes documents in **OpenSearch** for full-text search, and processes ingestion jobs asynchronously via **RabbitMQ** and **FastAPI**.

---

## Architecture Overview

```mermaid
flowchart TD
    Client["Client / API Consumer"] --> FastAPI["FastAPI Application (/api/v1)"]
    FastAPI -->|Create Source / Job + Outbox| PG["PostgreSQL (Source of Truth)"]
    FastAPI -->|Outbox Relay| RMQ["RabbitMQ (Durable Queue + DLQ)"]
    RMQ -->|Manual Ack / Retry| Worker["Background Ingestion Worker"]
    Worker --> Web["Website Connector (BS4 + Scrapy)"]
    Worker --> API["REST API Connector (HTTPX)"]
    Worker --> PDF["PDF Parser (PyMuPDF)"]
    Worker --> CSV["CSV Parser (Pandas)"]
    Worker --> JSON["JSON Parser"]
    Web & API & PDF & CSV & JSON --> Pipeline["Processing Pipeline (Clean, Normalize, Validate, Hash, Dedup)"]
    Pipeline -->|Upsert + Versions + Errors| PG
    Pipeline -->|Bulk Index + Sync Tracking| OS["OpenSearch (data_intelligence_documents)"]
    FastAPI -->|Search / Filter / Highlight| OS
```

### Design Principles
- **PostgreSQL is authoritative**: All sources, jobs, documents, version snapshots (`document_versions`), ingestion errors, and transactional outbox events reside in PostgreSQL.
- **OpenSearch is a derived index**: `search_indexed` and `search_index_error` are tracked per document in PostgreSQL so partial or full OpenSearch failures can be reconciled or re-indexed via `POST /api/v1/search/reindex` or `scripts/reconcile_and_reindex.py`.
- **Reliable async dispatch**: Jobs and outbox events are committed atomically in PostgreSQL before publishing persistent messages to RabbitMQ (`delivery_mode=2`, durable queues, manual acks, bounded retries, DLQ).
- **Security by default**: External HTTP(S) URLs and redirects undergo SSRF validation (blocking private, loopback, link-local, and metadata IPs via DNS resolution checks unless `ALLOW_PRIVATE_NETWORKS=true` for local testing); file uploads enforce extension sanitization and size limits; credentials come from environment variables and are redacted in logs and API responses.

---

## Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| Web Framework | FastAPI + Uvicorn |
| Validation & Settings | Pydantic v2 + Pydantic Settings |
| HTML & Crawling | BeautifulSoup4 (`lxml`) + Scrapy |
| HTTP Clients | HTTPX + Requests |
| Tabular & PDF Parsing | Pandas + PyMuPDF (`pymupdf`) |
| Relational Database & Migrations | PostgreSQL + SQLAlchemy 2 + Alembic |
| Search Engine | OpenSearch (`opensearch-py`) |
| Message Broker | RabbitMQ (`pika`) |
| Containerization | Docker + Docker Compose |
| Testing | Pytest |

---

## Repository Structure

```text
app/
  main.py                      # FastAPI app factory, lifespan, /health, error handlers
  api/
    dependencies.py            # FastAPI DI providers
    routes/
      sources.py               # /api/v1/sources
      ingestion.py             # /api/v1/ingestion/*
      documents.py             # /api/v1/documents/*
      search.py                # /api/v1/search & /api/v1/search/reindex
  connectors/
    base.py                    # StandardDocument, ConnectorResult, BaseConnector
    web/
      beautifulsoup_scraper.py # Single-page scraper + HTML extractor
      scrapy_crawler/          # Multi-page Scrapy spider, SSRF middleware, dedup pipeline
    api/rest_connector.py      # Configurable REST API connector (auth, pagination, retries)
    pdf/pdf_parser.py          # Page-level PDF extractor
    csv/csv_parser.py          # Pandas CSV normalizer
    json/json_parser.py        # Nested JSON flattener & parser
  processing/
    cleaner.py                 # HTML stripping, control char removal, whitespace cleanup
    normalizer.py              # Regex utilities, URL/date/field normalization
    validator.py               # Document schema & constraints validator
    deduplicator.py            # Deterministic UUIDv5 + SHA-256 deduplication
    pipeline.py                # Orchestrated processing pipeline
  database/
    models.py                  # ORM models (sources, ingestion_jobs, documents, document_versions, ingestion_errors, outbox_events)
    session.py                 # Engine, session factory, transactional scope
    repositories.py            # CRUD, versioning, outbox, error tracking
  search/
    opensearch_client.py       # OpenSearch client & health check
    index_manager.py           # Index mappings, bulk sync, failure recovery, re-index
    search_service.py          # Full-text, filters, pagination, sorting, highlighting
  messaging/
    rabbitmq.py                # Durable exchanges, main queue, DLX/DLQ topology
    publisher.py               # Persistent publish + transactional outbox relay
    consumer.py                # Manual ack, retry headers, DLQ routing
  workers/
    ingestion_worker.py        # Worker dispatcher & job execution
  services/
    ingestion_service.py       # Source registration, async job creation, file upload handling
    document_service.py        # Document queries & synchronized deletion
  schemas/                     # Pydantic API request/response schemas
  core/
    config.py                  # Environment settings
    logging.py                 # Structured JSON logger with secret redaction
    security.py                # SSRF URL validator, upload validation, secret masking
migrations/                    # Alembic environment & initial PostgreSQL schema
scripts/                       # Entrypoint and OpenSearch/outbox reconciliation script
sample_data/                   # Sample PDF, CSV, and JSON inputs
tests/                         # Unit, integration, and end-to-end test suites
```

---

## Database Schema

Managed by Alembic (`migrations/versions/0001_initial_schema.py`):
- `sources`: Registered data source configurations (`id`, `source_name`, `source_type`, `source_url`, `configuration` JSONB, `is_active`, timestamps).
- `ingestion_jobs`: Async job status and observability metrics (`id`, `source_id`, `status`, `job_type`, record counters, `statistics` JSONB, `error_message`, timestamps).
- `documents`: Normalized documents (`id`, `source_id`, `source_type`, `source_url`, `title`, `content`, `raw_content`, `content_hash`, `content_type`, `metadata` JSONB, `search_indexed`, `search_index_error`, timestamps).
- `document_versions`: Immutable historical snapshots created whenever a document's `content_hash` changes.
- `ingestion_errors`: Per-record or connector failures linked to `ingestion_jobs`.
- `outbox_events`: Transactional outbox table guaranteeing reliable job publishing to RabbitMQ.

---

## Running with Docker Compose

1. Copy `.env.example` to `.env` if customizing local configuration (default development credentials are included in `.env.example` and `docker-compose.yml`).
2. Start all 5 services (`postgres`, `rabbitmq`, `opensearch`, `api`, `worker`):
   ```bash
   docker compose up --build
   ```
3. Service endpoints:
   - **FastAPI Swagger UI**: `http://localhost:8000/docs`
   - **Health Check**: `http://localhost:8000/health`
   - **RabbitMQ Management**: `http://localhost:15672` (`guest` / `guest` in dev)
   - **OpenSearch**: `http://localhost:9200`

> **Production Security Note:** Development defaults disable the OpenSearch security plugin and use `postgres`/`guest` credentials. For production, supply strong credentials via secret manager / environment variables, enable TLS (`OPENSEARCH_USE_SSL=true`, `OPENSEARCH_VERIFY_CERTS=true`), set `ALLOW_PRIVATE_NETWORKS=false`, and restrict network exposure.

## Deployment

This is a multi-container backend: it needs the API, a worker, PostgreSQL, RabbitMQ, and OpenSearch. GitHub Actions validates every push, while a Docker-capable host runs the application.

1. Provision a Linux VM or managed container platform that supports persistent volumes and private service networking.
2. Clone this repository, copy `.env.example` to `.env`, and replace every development credential with a strong secret. Keep `.env` out of source control.
3. In production, use managed PostgreSQL/RabbitMQ/OpenSearch where available, or restrict the Compose service ports to the private network. Enable OpenSearch TLS and authentication.
4. Start the stack with:

   ```bash
   docker compose up -d --build
   ```

5. Confirm the service is ready at `http://YOUR_HOST:8000/health`; the OpenAPI UI is at `/docs`.

GitHub Pages cannot deploy this project because it serves only static sites and cannot run the required Python process or data services. The included GitHub Actions workflow runs the test suite on pushes and pull requests.

---

## Running Locally (Python Virtual Environment)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env

# Run database migrations (requires running PostgreSQL)
alembic upgrade head

# Start API server
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Start background worker (separate terminal)
python -m app.workers.ingestion_worker
```

---

## API Endpoints & Examples

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Application and dependency readiness check |
| `POST` | `/api/v1/sources` | Register a website, API, PDF, CSV, or JSON source |
| `GET` | `/api/v1/sources` | List registered sources (paginated, filterable) |
| `GET` | `/api/v1/sources/{id}` | Get source details |
| `DELETE` | `/api/v1/sources/{id}` | Delete source and cascaded records |
| `POST` | `/api/v1/ingestion/start` | Queue async ingestion job (`202 Accepted`) |
| `POST` | `/api/v1/ingestion/upload` | Upload PDF/CSV/JSON and queue job (`202 Accepted`) |
| `GET` | `/api/v1/ingestion/jobs` | List ingestion jobs |
| `GET` | `/api/v1/ingestion/jobs/{id}` | Get job status, statistics, and errors |
| `GET` | `/api/v1/documents` | List normalized documents |
| `GET` | `/api/v1/documents/{id}` | Get document and version history |
| `DELETE` | `/api/v1/documents/{id}` | Delete document from PostgreSQL & OpenSearch |
| `GET` | `/api/v1/search` | Full-text search with filters, sorting, pagination, highlights |
| `POST` | `/api/v1/search/reindex` | Re-index OpenSearch from PostgreSQL |

### Example: Register Website Source & Start Ingestion
```bash
curl -X POST http://localhost:8000/api/v1/sources \
  -H "Content-Type: application/json" \
  -d '{
    "source_name": "Example Docs",
    "source_type": "website",
    "source_url": "https://example.com/",
    "configuration": {"mode": "crawl", "max_pages": 10, "max_depth": 2}
  }'

curl -X POST http://localhost:8000/api/v1/ingestion/start \
  -H "Content-Type: application/json" \
  -d '{"source_id": "<SOURCE_UUID>"}'
```

### Example: Upload Sample File & Search
```bash
curl -X POST http://localhost:8000/api/v1/ingestion/upload \
  -F "file=@sample_data/sample_metrics.csv" \
  -F "source_name=Sample Metrics"

curl "http://localhost:8000/api/v1/search?q=OpenSearch&source_type=csv&page=1&page_size=10"
```

---

## Testing

Run the full automated Pytest suite:
```bash
pytest -v
```

### Known Limitations & Environment Notes
- Automated tests validate Scrapy crawling and single-page scraping against local `ThreadingHTTPServer` fixtures, REST API connector behavior against `httpx.MockTransport`, Alembic PostgreSQL DDL generation + SQLite schema execution, and OpenSearch/RabbitMQ integration using protocol-compatible in-memory fakes (`tests/fakes.py`).
- Live Docker Compose (`docker compose up --build`) and live external PostgreSQL/RabbitMQ/OpenSearch daemon checks require Docker Desktop / running infrastructure daemons (not installed in the local build environment where this codebase was developed).
- PDF parsing uses text extraction via PyMuPDF; scanned image-only PDFs without embedded text do not undergo OCR.
