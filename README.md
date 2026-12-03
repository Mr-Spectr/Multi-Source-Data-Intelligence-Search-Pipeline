# 🔎 Multi-Source Data Intelligence & Search Pipeline

[![CI](https://github.com/Mr-Spectr/Multi-Source-Data-Intelligence-Search-Pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Mr-Spectr/Multi-Source-Data-Intelligence-Search-Pipeline/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

> **Turn scattered files, websites, and APIs into one searchable library.**

This is a beginner-friendly data engineering project. Give it a web page, REST API, PDF, CSV, or JSON file; it cleans the information, removes duplicates, saves it safely, and makes it searchable through a simple web API.

## ✨ What can I do with it?

Imagine you collect product reports in CSV files, company policies in PDFs, public data from an API, and notes from websites. Searching each source separately is slow. This project gathers them into one place so you can search across all of them.

| You provide | The pipeline does | You get |
|---|---|---|
| 🌐 Website URL | Crawls permitted pages | Searchable web content |
| 🔌 REST API | Requests paginated records | Normalized API data |
| 📄 PDF | Extracts embedded text | Searchable document pages |
| 📊 CSV | Cleans columns and rows | Structured records |
| 🧩 JSON | Flattens nested objects | Searchable JSON documents |

## 🗺️ The big picture

```mermaid
flowchart LR
    A["🌐 Website\n🔌 API\n📄 PDF\n📊 CSV\n🧩 JSON"] --> B["⚙️ Ingestion worker"]
    B --> C["🧹 Clean, normalize\nand remove duplicates"]
    C --> D[("🗃️ PostgreSQL\nsource of truth")]
    C --> E[("🔎 OpenSearch\nfast search index")]
    F["👩‍💻 You / your app"] --> G["⚡ FastAPI"]
    G --> D
    G --> E
```

### Detailed architecture flow

The diagram below preserves the original, more technical view of the architecture. Use it after the overview when you want to see exactly how data travels through the services.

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

### Follow one item through the system

```mermaid
sequenceDiagram
    participant You as 👩‍💻 You
    participant API as ⚡ FastAPI
    participant Queue as 📨 RabbitMQ
    participant Worker as ⚙️ Worker
    participant Store as 🗃️ PostgreSQL
    participant Search as 🔎 OpenSearch

    You->>API: Upload CSV / register source
    API->>Store: Save source and job
    API->>Queue: Queue job safely
    Queue->>Worker: Deliver job
    Worker->>Worker: Parse → clean → validate → deduplicate
    Worker->>Store: Save documents and history
    Worker->>Search: Add documents to search index
    You->>API: Search for a phrase
    API->>Search: Find matching documents
    Search-->>You: Results with highlights
```

## 🧠 Learn the building blocks

| Icon | Name | Plain-English job |
|---|---|---|
| ⚡ | **FastAPI** | The front door. It gives you URLs such as `/docs` and `/api/v1/search`. |
| 🗃️ | **PostgreSQL** | The reliable notebook. It stores sources, jobs, documents, errors, and previous versions. |
| 📨 | **RabbitMQ** | The task queue. It lets slow imports run in the background instead of making you wait. |
| ⚙️ | **Worker** | The background helper that performs imports. |
| 🔎 | **OpenSearch** | The fast librarian. It finds matching words and highlights them. |
| 🐳 | **Docker Compose** | The starter button that runs all five pieces together. |

> **Why both PostgreSQL and OpenSearch?** PostgreSQL is the permanent record. OpenSearch is a fast, rebuildable copy optimized for searching.

---

## 🚀 Quick start — run it on your machine

### 1. Install the only prerequisite

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and make sure it is running. Then open PowerShell or a terminal in this project folder.

Check your installation:

```bash
docker --version
docker compose version
```

### 2. Start the complete stack

```bash
docker compose up --build
```

The first run downloads images, so give it a few minutes. Keep this terminal open until the services have started.

### 3. Open the interactive API playground

Open **[http://localhost:8000/docs](http://localhost:8000/docs)** in your browser. This is Swagger UI: click any endpoint, choose **Try it out**, enter data, and press **Execute**—no frontend or API client is required.

Also useful:

| Open this | What it tells you |
|---|---|
| [http://localhost:8000/health](http://localhost:8000/health) | Whether the application is healthy |
| [http://localhost:8000/docs](http://localhost:8000/docs) | Interactive API documentation |
| [http://localhost:15672](http://localhost:15672) | RabbitMQ dashboard (`guest` / `guest`, development only) |
| [http://localhost:9200](http://localhost:9200) | OpenSearch service response |

### 4. Stop it when you are finished

Press <kbd>Ctrl</kbd> + <kbd>C</kbd>, then run:

```bash
docker compose down
```

Your database and index data remain in Docker volumes. Add `-v` only when you intentionally want to delete that local data.

---

## 🎯 Your first experiment

Try importing the included CSV file. With the stack running, open a second terminal in this folder and run:

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/upload \
  -F "file=@sample_data/sample_metrics.csv" \
  -F "source_name=Sample Metrics"
```

The response includes a job ID. Watch the worker logs in the terminal running Docker, then search for content:

```bash
curl "http://localhost:8000/api/v1/search?q=OpenSearch&source_type=csv&page=1&page_size=10"
```

**Windows PowerShell tip:** `curl` may be an alias. If the command behaves unexpectedly, use `curl.exe` instead of `curl`.

### Try a website next

1. In [Swagger UI](http://localhost:8000/docs), open `POST /api/v1/sources`.
2. Click **Try it out** and paste this example body:

```json
{
  "source_name": "Example Docs",
  "source_type": "website",
  "source_url": "https://example.com/",
  "configuration": {
    "mode": "crawl",
    "max_pages": 10,
    "max_depth": 2
  }
}
```

3. Execute it and copy the returned `id`.
4. Open `POST /api/v1/ingestion/start`, insert the source ID, and execute it.
5. Check `GET /api/v1/ingestion/jobs/{job_id}` until its status is complete.
6. Use `GET /api/v1/search` to explore the imported content.

> **Safe crawling:** The application respects configured limits and blocks private, loopback, link-local, and cloud-metadata targets by default. Only ingest content you are allowed to access.

---

## 🧰 What is inside the box?

```text
app/
├── api/          # 🌐 HTTP endpoints (the API front door)
├── connectors/   # 🔌 Readers for websites, APIs, PDFs, CSV, and JSON
├── processing/   # 🧹 Cleaning, validation, normalization, deduplication
├── database/     # 🗃️ Database models and repository code
├── messaging/    # 📨 RabbitMQ publishing and retry logic
├── search/       # 🔎 OpenSearch index and query code
├── services/     # 🤝 Business logic used by the API and worker
└── workers/      # ⚙️ Background ingestion worker
migrations/       # 🧱 Database schema changes (Alembic)
sample_data/      # 🧪 Small files for your first experiments
tests/            # ✅ Automated checks
```

## 🛣️ API map

| Goal | Start here |
|---|---|
| Is everything running? | `GET /health` |
| Add a website/API source | `POST /api/v1/sources` |
| Upload a PDF, CSV, or JSON file | `POST /api/v1/ingestion/upload` |
| Start an import from a saved source | `POST /api/v1/ingestion/start` |
| Check import progress | `GET /api/v1/ingestion/jobs/{job_id}` |
| Browse imported documents | `GET /api/v1/documents` |
| Search every source | `GET /api/v1/search?q=your+words` |
| Rebuild the search index | `POST /api/v1/search/reindex` |

Full interactive details and request schemas are always available at [Swagger UI](http://localhost:8000/docs) while the application is running.

---

## 🧪 Learn by testing

You can run the test suite without starting Docker:

```bash
python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS / Linux (use this instead of the line above)
# source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
pytest -q
```

The tests cover parsing, processing, the API, retries, indexing behavior, and an end-to-end five-source flow. They use test doubles for external services, so the suite stays quick and safe to run locally.

## 🏗️ Build it from source (without Docker)

This path is useful when you want to inspect or change the Python code. You will need running PostgreSQL, RabbitMQ, and OpenSearch services first.

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt

# Windows PowerShell
Copy-Item .env.example .env

alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000

# New terminal: start the background worker
python -m app.workers.ingestion_worker
```

## 🧩 Technology choices

| Need | Tool | Why it is here |
|---|---|---|
| API | FastAPI + Uvicorn | Clear, fast Python web endpoints and automatic docs |
| Data validation | Pydantic | Catches invalid input early |
| Database | PostgreSQL + SQLAlchemy + Alembic | Durable data plus tracked schema migrations |
| Web import | BeautifulSoup + Scrapy | Single-page and multi-page website ingestion |
| File import | Pandas + PyMuPDF | CSV parsing and PDF text extraction |
| Background work | RabbitMQ + Pika | Reliable asynchronous ingestion jobs |
| Search | OpenSearch | Full-text search, filters, sorting, highlights |
| Containers | Docker Compose | One command to run the complete local system |

## 🔐 Security and reliability, in human terms

- **No secret values in the repository:** copy `.env.example` to `.env`; `.env` is ignored by Git.
- **Safer URL imports:** SSRF checks block internal/private network targets by default.
- **Reliable jobs:** a transactional outbox saves a job before RabbitMQ receives it, reducing the risk of a lost task.
- **Retries and dead-letter queue:** repeatedly failing jobs are kept for inspection instead of disappearing.
- **Document history:** changed documents keep previous versions.
- **Search can be repaired:** PostgreSQL remains authoritative, and the search index can be rebuilt.

## 🌍 Deployment overview

For a real deployment, use a Linux server or container platform with persistent volumes and private service networking. GitHub Actions checks every push, but GitHub Pages cannot run this Python + database + queue + search stack.

Before exposing it publicly:

1. Replace every development password in `.env` with a unique strong secret.
2. Do not expose PostgreSQL, RabbitMQ, or OpenSearch to the public internet.
3. Enable OpenSearch authentication and TLS; the supplied Compose configuration is intentionally convenient for local development.
4. Put the API behind HTTPS (for example, Caddy or Nginx), configure backups, and use a server with adequate memory for OpenSearch.

Then start it with:

```bash
docker compose up -d --build
```

## ⚠️ Current limitations

- PDF import extracts embedded text; image-only scanned PDFs need an OCR extension.
- Live Docker integration needs Docker Desktop or a compatible Docker host.
- The included development Compose profile prioritizes easy learning over production security.

## 🤝 Next learning challenges

- Add an OCR connector for scanned PDFs.
- Add a small web frontend that calls the search endpoint.
- Add authentication for API users.
- Add source scheduling (for example, re-crawl a website daily).
- Deploy the stack to a VPS and add a GitHub Actions SSH deployment workflow.

---

If you build something with this project, open an issue or share what you learned. Happy exploring! 🚀
