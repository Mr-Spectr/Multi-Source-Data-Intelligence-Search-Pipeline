# PROJECT SPECIFICATION
# Multi-Source Data Intelligence & Search Pipeline

**Project Type:** End-to-End Data Engineering / Backend Application  
**Language:** Python  
**Development Approach:** Modular, test-driven, phase-by-phase implementation  
**Primary Goal:** Build a fully functional multi-source data ingestion, processing, storage and search platform.

---

# 1. AGENT ROLE AND EXECUTION RULES

You are an autonomous Senior Python Backend Engineer and Data Engineer.

Your responsibility is to design, implement, test, debug and document this entire project inside the current repository.

## Mandatory execution rules

1. Inspect the existing repository before making changes.
2. Do not overwrite existing files without understanding their contents.
3. Follow the architecture and requirements defined in this specification.
4. Implement actual functionality rather than generating placeholder files.
5. Work in small, independently testable phases.
6. Execute relevant tests after implementing each module.
7. Fix errors before moving to the next phase.
8. Maintain a clear record of completed and pending tasks.
9. Do not claim functionality is implemented unless it has been tested.
10. Do not skip features silently. Report any limitations or deviations.
11. Use sensible engineering defaults when minor implementation decisions are unspecified.
12. Avoid unnecessary dependencies, frameworks and architectural complexity.
13. Keep code modular, readable, typed and maintainable.
14. Never hardcode passwords, API keys or secrets.
15. Do not ask for approval after every small implementation step. Continue autonomously unless a genuinely blocking decision or user permission is required.

## Development strategy

Implement the project incrementally.

For every phase:

- Inspect relevant existing code.
- Implement the required functionality.
- Create or update tests.
- Run the tests.
- Fix failures.
- Update project documentation.
- Update the project progress checklist.
- Proceed to the next phase only when the acceptance criteria are met.

---

# 2. PROJECT OBJECTIVE

Build a Multi-Source Data Intelligence & Search Pipeline that collects heterogeneous data from:

1. Websites.
2. External REST APIs.
3. PDF documents.
4. CSV files.
5. JSON files.

The application must process the collected information through a common data pipeline.

The pipeline must support:

- Data extraction.
- Parsing.
- Cleaning.
- Normalization.
- Validation.
- Deduplication.
- Structured storage.
- Full-text indexing.
- Search and retrieval.

Users must be able to submit ingestion requests and search collected data through REST APIs.

The system must support asynchronous ingestion using RabbitMQ.

---

# 3. TECHNOLOGY STACK

Use the following technologies.

| Component | Required Technology |
|---|---|
| Programming language | Python |
| Backend framework | FastAPI |
| HTTP requests | HTTPX or Requests |
| HTML parsing | BeautifulSoup |
| Website crawling | Scrapy |
| Tabular processing | Pandas |
| Text processing | Regex |
| PDF extraction | PyMuPDF or pypdf |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Database migrations | Alembic |
| Search engine | OpenSearch |
| Message broker | RabbitMQ |
| Data validation | Pydantic |
| Containerization | Docker |
| Multi-container orchestration | Docker Compose |
| Testing | Pytest |

Do not introduce FAISS, ChromaDB or other vector databases into the core version.

The primary search implementation must use OpenSearch full-text search.

---

# 4. SYSTEM ARCHITECTURE

Implement the following logical architecture.

CLIENT
  |
  v
FASTAPI APPLICATION
  |
  +---- Source Management
  |
  +---- Ingestion API
  |
  +---- Document API
  |
  +---- Search API
  |
  v
POSTGRESQL: CREATE INGESTION JOB
  |
  v
RABBITMQ: PUBLISH INGESTION MESSAGE
  |
  v
BACKGROUND INGESTION WORKER
  |
  +---- Website Connector
  |       +---- Requests
  |       +---- BeautifulSoup
  |       +---- Scrapy
  |
  +---- REST API Connector
  |
  +---- PDF Connector
  |
  +---- CSV Connector
  |
  +---- JSON Connector
  |
  v
DATA PROCESSING PIPELINE
  |
  +---- Cleaning
  +---- Parsing
  +---- Normalization
  +---- Validation
  +---- Deduplication
  |
  v
POSTGRESQL: PERSIST NORMALIZED DATA
  |
  v
OPENSEARCH: INDEX DOCUMENTS
  |
  v
FASTAPI SEARCH ENDPOINT
  |
  v
CLIENT RECEIVES SEARCH RESULTS

## Architecture principles

- PostgreSQL is the primary source of truth.
- OpenSearch is a derived search index.
- RabbitMQ handles asynchronous ingestion jobs.
- FastAPI handles HTTP requests and API orchestration.
- Workers execute long-running ingestion tasks.
- Connectors are independent of persistence logic.
- All connectors produce a standardized internal document structure.
- The system must recover from partial failures.

---

# 5. FUNCTIONAL REQUIREMENTS

## MODULE A: WEBSITE SCRAPING AND CRAWLING

Implement two scraping modes.

### A1. Single-page scraping

Input:
- Website URL.

Operations:
- Validate the URL.
- Send HTTP request.
- Handle redirects and status codes.
- Parse HTML with BeautifulSoup.
- Extract page title.
- Extract headings.
- Extract paragraphs.
- Extract relevant links.
- Extract metadata where available.
- Generate a normalized document.

### A2. Multi-page crawling

Use Scrapy for actual crawling functionality.

Requirements:
- Accept a starting URL.
- Discover internal links.
- Crawl pages within the configured allowed domain.
- Maintain visited URL tracking.
- Avoid duplicate URLs.
- Support configurable maximum pages.
- Support configurable crawl depth.
- Support request concurrency limits.
- Handle failed requests.
- Respect robots.txt and applicable website policies.
- Respect rate limits.
- Avoid infinite crawling loops.

Do not use Scrapy merely as an unused dependency. Implement working spiders, request scheduling and item pipelines.

## MODULE B: REST API CONNECTOR

Build a configurable REST API ingestion connector.

Requirements:
- GET requests.
- Configurable headers.
- Query parameters.
- Bearer token authentication.
- API key authentication.
- JSON response parsing.
- Pagination.
- Timeouts.
- HTTP status handling.
- Rate-limit handling.
- Bounded retries.
- Exponential backoff.

Credentials must come from environment variables or secure configuration.

Support configurable endpoints rather than hardcoding one specific external API.

## MODULE C: PDF PARSER

Requirements:
- Accept PDF files.
- Extract text page by page.
- Preserve page numbers.
- Extract document metadata where available.
- Handle empty pages.
- Handle malformed PDFs.
- Record parsing errors.

OCR is optional and must not be claimed unless implemented.

## MODULE D: CSV PARSER

Use Pandas.

Requirements:
- Read CSV files.
- Normalize column names.
- Handle missing values.
- Handle inconsistent data types.
- Support configurable encoding.
- Support configurable delimiters.
- Convert rows into standardized records.
- Validate extracted records.

## MODULE E: JSON PARSER

Requirements:
- Parse JSON files.
- Support nested objects.
- Support arrays.
- Flatten nested structures where appropriate.
- Preserve original JSON.
- Handle malformed JSON.
- Convert parsed data into standardized records.

---

# 6. STANDARDIZED DATA MODEL

Every connector must produce a common internal document structure.

Example:

{
  "document_id": "uuid",
  "source_id": "uuid",
  "source_type": "website",
  "source_name": "Example Source",
  "source_url": "https://example.com/article",
  "title": "Example Article",
  "content": "Extracted document content",
  "content_type": "article",
  "content_hash": "sha256-hash",
  "metadata": {
    "author": null,
    "published_date": null,
    "page_number": null
  }
}

Requirements:

- Use UUIDs for identifiers.
- Allow optional fields.
- Preserve source-specific metadata.
- Maintain source provenance.
- Distinguish raw and normalized content.
- Use deterministic content hashes.

The document model must work for website, API, PDF, CSV and JSON sources.

---

# 7. DATA PROCESSING PIPELINE

Implement reusable processing components.

## 7.1 Cleaning

- Remove HTML tags.
- Normalize whitespace.
- Remove unwanted control characters.
- Remove irrelevant boilerplate where appropriate.
- Preserve meaningful textual content.

## 7.2 Normalization

- Normalize field names.
- Normalize URLs.
- Normalize date formats.
- Normalize strings.
- Handle null and missing values.
- Standardize data types.

## 7.3 Regex processing

Use Regex for appropriate tasks, such as:
- Whitespace normalization.
- Pattern-based extraction.
- Date-format validation.
- Email extraction where relevant.
- Text cleanup.

Avoid unnecessary or destructive Regex transformations.

## 7.4 Validation

Validate:
- Source type.
- Required fields.
- URLs.
- Content length.
- Data types.
- Metadata structure.

Return meaningful validation errors.

## 7.5 Deduplication

Implement:
- URL-based duplicate detection.
- Content-hash-based duplicate detection.
- Stable document identifiers.
- Duplicate update detection.
- Idempotent ingestion.

If content changes, update the existing document and record the appropriate version rather than blindly inserting another copy.

Preserve raw source data where practical.

---

# 8. POSTGRESQL DATABASE

Use PostgreSQL with SQLAlchemy ORM and Alembic migrations.

Create the following tables.

## 8.1 sources

Fields:
- id
- source_name
- source_type
- source_url
- configuration
- is_active
- created_at
- updated_at

## 8.2 ingestion_jobs

Fields:
- id
- source_id
- status
- job_type
- total_records
- processed_records
- inserted_records
- updated_records
- skipped_records
- failed_records
- error_message
- started_at
- completed_at
- created_at

## 8.3 documents

Fields:
- id
- source_id
- source_type
- source_url
- title
- content
- content_hash
- content_type
- metadata
- created_at
- updated_at

## 8.4 document_versions

Track content changes and historical versions.

Fields:
- id
- document_id
- content_hash
- content
- created_at

## 8.5 ingestion_errors

Fields:
- id
- job_id
- document_reference
- error_type
- error_message
- created_at

Database requirements:
- UUID primary keys.
- Foreign keys.
- Appropriate unique constraints.
- Indexes for frequently accessed fields.
- JSONB metadata.
- Transactions.
- Database connection management.
- Alembic migration support.

PostgreSQL must be used in the actual application. Do not silently substitute SQLite.

---

# 9. OPENSEARCH INTEGRATION

Create an OpenSearch index:

data_intelligence_documents

Implement:

1. Index creation.
2. Explicit field mappings.
3. Document indexing.
4. Document updates.
5. Document deletion.
6. Bulk indexing.
7. Full-text search.
8. Exact and filtered search.
9. Source-type filtering.
10. Content-type filtering.
11. Pagination.
12. Sorting.
13. Search result highlighting.

Index fields should include:
- document_id
- title
- content
- source_type
- source_url
- content_type
- metadata
- created_at
- updated_at

PostgreSQL remains authoritative.

Implement:
- Index synchronization.
- Failure recovery.
- Re-indexing from PostgreSQL.
- Handling of partial bulk indexing failures.

Do not rely on a successful PostgreSQL write to assume that OpenSearch indexing also succeeded.

---

# 10. RABBITMQ AND BACKGROUND WORKERS

Implement actual asynchronous ingestion.

Workflow:

1. Client submits an ingestion request.
2. FastAPI validates the request.
3. PostgreSQL creates an ingestion job.
4. FastAPI publishes the job message.
5. RabbitMQ delivers the message to a worker.
6. Worker identifies the connector.
7. Worker executes extraction.
8. Processing pipeline normalizes the records.
9. PostgreSQL persists the records.
10. OpenSearch indexes the documents.
11. Worker updates job statistics and status.
12. Worker acknowledges successful processing.

Implement:
- Durable queues.
- Persistent messages.
- Manual acknowledgements.
- Retry policies.
- Dead-letter queue.
- Idempotent consumers.
- Failure tracking.
- Job status monitoring.

The worker must not acknowledge a message before successful processing.

Handle the failure case where PostgreSQL succeeds but OpenSearch fails. Support retries and reconciliation.

Use a transactional outbox or another reliable publishing strategy to avoid losing jobs between database commits and RabbitMQ publishing.

---

# 11. FASTAPI ENDPOINTS

Implement API versioning using `/api/v1`.

## Source management

POST /api/v1/sources  
GET /api/v1/sources  
GET /api/v1/sources/{id}  
DELETE /api/v1/sources/{id}

## Ingestion

POST /api/v1/ingestion/start  
GET /api/v1/ingestion/jobs  
GET /api/v1/ingestion/jobs/{id}  
POST /api/v1/ingestion/upload

## Documents

GET /api/v1/documents  
GET /api/v1/documents/{id}  
DELETE /api/v1/documents/{id}

## Search

GET /api/v1/search

## Health

GET /health

Requirements:
- Pydantic request and response schemas.
- Appropriate HTTP status codes.
- Input validation.
- Consistent error responses.
- Pagination.
- Dependency injection.
- Proper database session management.
- OpenAPI documentation.

Asynchronous ingestion requests should return HTTP 202 Accepted with a job ID.

---

# 12. SECURITY AND RELIABILITY

Implement:

- URL validation.
- SSRF protection.
- Private and loopback IP blocking.
- Redirect validation.
- DNS resolution validation.
- Upload size restrictions.
- File-type validation.
- Timeouts.
- Bounded retries.
- Concurrency limits.
- Environment-based credentials.
- Structured logging.
- Error tracking.

For website scraping:
- Respect robots.txt and website policies.
- Do not bypass CAPTCHAs or authentication.
- Do not access restricted resources.
- Do not crawl outside the permitted domain.

Never expose API keys or passwords in logs, responses or source code.

---

# 13. REPOSITORY STRUCTURE

Use the following modular structure.

app/
    main.py

    api/
        routes/
            sources.py
            ingestion.py
            documents.py
            search.py
        dependencies.py

    connectors/
        base.py
        web/
            beautifulsoup_scraper.py
            scrapy_crawler/
        api/
            rest_connector.py
        pdf/
            pdf_parser.py
        csv/
            csv_parser.py
        json/
            json_parser.py

    processing/
        cleaner.py
        normalizer.py
        validator.py
        deduplicator.py
        pipeline.py

    database/
        models.py
        session.py
        repositories.py

    search/
        opensearch_client.py
        index_manager.py
        search_service.py

    messaging/
        rabbitmq.py
        publisher.py
        consumer.py

    workers/
        ingestion_worker.py

    services/
        ingestion_service.py
        document_service.py

    schemas/
        source.py
        document.py
        ingestion.py
        search.py

    core/
        config.py
        logging.py
        security.py

migrations/
tests/
    unit/
    integration/
    e2e/

scripts/
sample_data/

Dockerfile
docker-compose.yml
requirements.txt
.env.example
.gitignore
README.md

Adapt the structure only when there is a justified technical reason.

Do not create unused or empty files.

---

# 14. DOCKER CONFIGURATION

Docker Compose must run:

1. FastAPI application.
2. PostgreSQL.
3. RabbitMQ.
4. OpenSearch.
5. Ingestion worker.

Requirements:
- Persistent volumes.
- Health checks.
- Environment configuration.
- Service readiness checks.
- Proper service dependencies.
- Separate worker process.
- Development-friendly logging.

The entire application must start using:

docker compose up --build

Expected local endpoints:

FastAPI Swagger:
http://localhost:8000/docs

RabbitMQ Management:
http://localhost:15672

OpenSearch:
http://localhost:9200

Use development-only credentials locally and document production secret management.

---

# 15. IMPLEMENTATION PHASES

Follow this exact implementation order.

## PHASE 1: Project initialization

- Inspect repository.
- Create project structure.
- Set up virtual environment.
- Create requirements.txt.
- Configure environment variables.
- Implement logging.
- Implement FastAPI application.
- Implement health endpoint.

Acceptance criteria:
- Application starts.
- Health endpoint works.
- Configuration is loaded correctly.

## PHASE 2: PostgreSQL

- Configure SQLAlchemy.
- Create database models.
- Implement database sessions.
- Implement repositories.
- Configure Alembic.
- Generate initial migration.
- Verify database persistence.

Acceptance criteria:
- Migrations execute.
- All required tables exist.
- CRUD operations work.

## PHASE 3: Website ingestion

- Implement BeautifulSoup scraper.
- Implement URL validation.
- Implement internal link discovery.
- Implement Scrapy spider.
- Implement page limits and depth.
- Implement deduplication of URLs.
- Implement HTML extraction.

Acceptance criteria:
- Single-page extraction works.
- Multi-page crawling works.
- Duplicate URLs are avoided.
- Scraped data follows the standard document schema.

## PHASE 4: REST API ingestion

- Implement configurable API connector.
- Add headers and authentication.
- Add pagination.
- Add timeouts and retries.
- Add JSON parsing.
- Add failure handling.

Acceptance criteria:
- A working public test API can be ingested.
- Records are normalized correctly.

## PHASE 5: PDF, CSV and JSON ingestion

Implement all three file connectors.

Acceptance criteria:
- Sample files for all formats parse successfully.
- Malformed inputs fail gracefully.
- Extracted records follow the standard schema.

## PHASE 6: Data processing

Implement:
- Cleaning.
- Normalization.
- Regex utilities.
- Validation.
- Deduplication.
- Content hashing.

Acceptance criteria:
- Processing is repeatable.
- Duplicate records are detected.
- Invalid records are handled safely.
- Original content is not unnecessarily destroyed.

## PHASE 7: OpenSearch

- Configure OpenSearch client.
- Create mappings.
- Implement indexing.
- Implement bulk indexing.
- Implement updates and deletion.
- Implement full-text search.
- Implement filters and pagination.
- Implement re-indexing.

Acceptance criteria:
- PostgreSQL records can be indexed.
- Search returns relevant documents.
- Source metadata is preserved.
- Failed indexing can be recovered.

## PHASE 8: RabbitMQ

- Configure RabbitMQ.
- Implement publisher.
- Implement consumer.
- Create durable queues.
- Implement worker.
- Implement acknowledgements.
- Implement retries.
- Implement dead-letter queue.
- Integrate job tracking.

Acceptance criteria:
- API requests produce real RabbitMQ jobs.
- Workers consume and process jobs.
- Job statuses are updated.
- Failures are handled safely.

## PHASE 9: FastAPI integration

Implement all documented endpoints.

Acceptance criteria:
- Source registration works.
- Ingestion jobs can be submitted.
- Job status can be queried.
- File uploads work.
- Documents can be retrieved.
- Search works through REST endpoints.

## PHASE 10: End-to-end integration

Connect all components.

Acceptance criteria:
- Website ingestion works end to end.
- API ingestion works end to end.
- PDF ingestion works end to end.
- CSV ingestion works end to end.
- JSON ingestion works end to end.
- Records are stored in PostgreSQL.
- Records are indexed in OpenSearch.
- Search results are accessible through FastAPI.

## PHASE 11: Docker

- Create Dockerfile.
- Create Docker Compose configuration.
- Configure persistent volumes.
- Configure health checks.
- Start all services.
- Test complete workflow.

Acceptance criteria:
- One Docker Compose command starts the application.
- All services become healthy.
- Data persists after service restarts.

## PHASE 12: Testing and documentation

- Create unit tests.
- Create integration tests.
- Create end-to-end tests.
- Fix all test failures.
- Document setup and execution.
- Add sample input data.
- Document architecture and APIs.

Acceptance criteria:
- Automated tests pass.
- Clean startup is verified.
- README is complete.
- Known limitations are documented.

---

# 16. TESTING REQUIREMENTS

Use Pytest.

Create tests for:

WEBSITE:
- Valid URL.
- Invalid URL.
- HTML extraction.
- Internal link discovery.
- Crawl depth.
- Duplicate URL detection.
- HTTP failures.

REST API:
- Successful response.
- Authentication.
- Pagination.
- Invalid JSON.
- Timeout.
- Rate limiting.
- Retry behavior.

PDF:
- Valid PDF.
- Empty PDF.
- Malformed PDF.
- Page-level extraction.

CSV:
- Valid CSV.
- Missing fields.
- Inconsistent data types.
- Different encodings.

JSON:
- Valid JSON.
- Nested JSON.
- Arrays.
- Malformed JSON.

PROCESSING:
- Cleaning.
- Normalization.
- Regex.
- Validation.
- Duplicate detection.
- Content hashing.

DATABASE:
- Insert.
- Update.
- Delete.
- Transaction rollback.
- Migration execution.

OPENSEARCH:
- Index creation.
- Indexing.
- Bulk indexing.
- Search.
- Filtering.
- Pagination.
- Re-indexing.

RABBITMQ:
- Publishing.
- Consumption.
- Acknowledgement.
- Retry.
- Dead-letter handling.
- Duplicate message handling.

INTEGRATION:
- Full website ingestion.
- Full REST API ingestion.
- Full file ingestion.
- Search after ingestion.
- Service restart and persistence.

Use deterministic local fixtures and mocked external services for automated tests. Do not make core tests depend on arbitrary live websites.

---

# 17. OBSERVABILITY AND JOB STATISTICS

Track the following ingestion statistics:

- Pages discovered.
- Pages successfully scraped.
- API records retrieved.
- Files processed.
- Records extracted.
- Records inserted.
- Records updated.
- Records skipped.
- Duplicate records.
- Failed records.
- Processing duration.

Use structured logging with:
- Timestamp.
- Log level.
- Job ID.
- Source ID.
- Component.
- Event.
- Error details.

Expose job progress through the ingestion job API.

---

# 18. FINAL PROJECT DELIVERABLES

The repository must include:

1. Working Python application.
2. Five ingestion connectors.
3. Data cleaning and normalization pipeline.
4. Regex-based utilities.
5. Deduplication mechanism.
6. PostgreSQL database and migrations.
7. OpenSearch indexing and search.
8. RabbitMQ messaging.
9. Background ingestion workers.
10. FastAPI endpoints.
11. Dockerfile.
12. Docker Compose configuration.
13. Unit tests.
14. Integration tests.
15. End-to-end tests.
16. Sample data.
17. .env.example.
18. Comprehensive README.
19. Architecture diagram.
20. API request and response examples.

---

# 19. FINAL ACCEPTANCE TEST

Before declaring the project complete, execute this exact workflow.

1. Start the entire application through Docker Compose.
2. Verify PostgreSQL, RabbitMQ and OpenSearch health.
3. Register a website source through FastAPI.
4. Submit a website ingestion job.
5. Confirm the job is published to RabbitMQ.
6. Confirm the worker consumes the job.
7. Confirm website content is extracted.
8. Confirm content is cleaned and normalized.
9. Confirm duplicates are detected.
10. Confirm records are stored in PostgreSQL.
11. Confirm records are indexed in OpenSearch.
12. Search using FastAPI.
13. Verify results contain relevant content and original source URLs.
14. Ingest a REST API response.
15. Upload and process a PDF.
16. Upload and process a CSV.
17. Upload and process a JSON file.
18. Verify job statistics.
19. Test failure and retry scenarios.
20. Run the full automated test suite.

Do not mark a step complete without actual verification.

---

# 20. FINAL REPORT

When all implementation phases are complete, produce a final report containing:

- Implemented features.
- Architecture overview.
- Technologies actually used.
- Repository structure.
- Database schema.
- API endpoint list.
- Ingestion workflow.
- Search workflow.
- Docker startup instructions.
- Test execution results.
- Known bugs or limitations.
- Features not implemented.
- Exact commands to run the application.

Clearly distinguish between:
- Implemented and tested.
- Implemented but not fully tested.
- Not implemented.

Never exaggerate project capabilities.

**PRIMARY SUCCESS CRITERION:**

A user must be able to submit data from any of the five supported source types, have it processed asynchronously through RabbitMQ, store normalized records in PostgreSQL, index them in OpenSearch and retrieve relevant results through FastAPI.

Build this complete working workflow before adding optional features.