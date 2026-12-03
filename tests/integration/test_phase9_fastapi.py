"""Phase 9 integration tests: FastAPI endpoints, validation, uploads, documents, and search."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.database.session import create_db_engine
from app.main import create_app
from app.messaging.consumer import RabbitMQConsumer
from app.messaging.publisher import RabbitMQPublisher
from app.workers.ingestion_worker import IngestionWorker
from tests.fakes import InMemoryOpenSearchClient, InMemoryRabbitMQBroker


@pytest.fixture()
def api_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_url = f"sqlite:///{(tmp_path / 'phase9_api.db').as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_db_engine(db_url)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    broker = InMemoryRabbitMQBroker()
    os_client = InMemoryOpenSearchClient()
    settings = Settings(
        app_env="test",
        upload_dir=str(tmp_path / "uploads"),
        max_upload_size_mb=1,
        log_format="text",
    )
    publisher = RabbitMQPublisher(settings=settings, connection_factory=broker.connection_factory)
    app = create_app(
        settings=settings,
        session_factory=session_factory,
        opensearch_client=os_client,
        rabbitmq_publisher=publisher,
    )
    return app, session_factory, broker, os_client, settings


def test_source_management_endpoints(api_context, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, _, _, _ = api_context
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )

    with TestClient(app) as client:
        # Health & OpenAPI check
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["checks"]["database"] == "healthy"
        assert health.json()["checks"]["opensearch"] == "healthy"
        assert client.get("/openapi.json").status_code == 200

        # Register website source
        create_resp = client.post(
            "/api/v1/sources",
            json={
                "source_name": "Tech Docs",
                "source_type": "website",
                "source_url": "https://example.com/docs",
                "configuration": {"max_pages": 5, "api_key": "should-be-masked"},
            },
        )
        assert create_resp.status_code == 201
        src = create_resp.json()
        assert src["configuration"]["api_key"] == "***REDACTED***"
        src_id = src["id"]

        # Duplicate source name returns 409
        dup_resp = client.post(
            "/api/v1/sources",
            json={
                "source_name": "Tech Docs",
                "source_type": "website",
                "source_url": "https://example.com/docs",
            },
        )
        assert dup_resp.status_code == 409

        # SSRF blocked URL returns 400
        ssrf_resp = client.post(
            "/api/v1/sources",
            json={
                "source_name": "Internal Admin",
                "source_type": "website",
                "source_url": "http://127.0.0.1:8080/admin",
            },
        )
        assert ssrf_resp.status_code == 400

        # List & get & delete
        list_resp = client.get("/api/v1/sources?source_type=website")
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 1

        assert client.get(f"/api/v1/sources/{src_id}").status_code == 200
        assert client.delete(f"/api/v1/sources/{src_id}").status_code == 204
        assert client.get(f"/api/v1/sources/{src_id}").status_code == 404


def test_upload_start_worker_documents_and_search_endpoints(api_context) -> None:
    app, session_factory, broker, os_client, settings = api_context

    with TestClient(app) as client:
        # Invalid extension rejected
        bad_upload = client.post(
            "/api/v1/ingestion/upload",
            files={"file": ("script.exe", b"binary", "application/octet-stream")},
        )
        assert bad_upload.status_code == 400

        # Valid CSV upload -> 202 Accepted
        csv_bytes = (
            b"title,category,notes\n"
            b"FastAPI Gateway,backend,Handles REST ingestion requests\n"
            b"OpenSearch Cluster,search,Indexes normalized documents\n"
        )
        upload_resp = client.post(
            "/api/v1/ingestion/upload",
            files={"file": ("services.csv", csv_bytes, "text/csv")},
            data={"source_name": "Service Catalog CSV"},
        )
        assert upload_resp.status_code == 202
        job_info = upload_resp.json()
        job_id = job_info["job_id"]
        assert job_info["status"] == "queued"

        # Worker consumes the RabbitMQ message
        worker = IngestionWorker(
            session_factory=session_factory,
            opensearch_client=os_client,
            settings=settings,
        )
        RabbitMQConsumer(
            handler=worker.process_job_message,
            settings=settings,
            connection_factory=broker.connection_factory,
        ).consume_forever()

        # Check job status & stats
        job_resp = client.get(f"/api/v1/ingestion/jobs/{job_id}")
        assert job_resp.status_code == 200
        job_data = job_resp.json()
        assert job_data["status"] == "completed"
        assert job_data["inserted_records"] == 2

        jobs_list = client.get("/api/v1/ingestion/jobs")
        assert jobs_list.status_code == 200
        assert jobs_list.json()["total"] == 1

        # List & get documents
        docs_resp = client.get("/api/v1/documents?source_type=csv")
        assert docs_resp.status_code == 200
        assert docs_resp.json()["total"] == 2
        doc_id = docs_resp.json()["items"][0]["id"]
        assert client.get(f"/api/v1/documents/{doc_id}").status_code == 200

        # Search via OpenSearch endpoint
        search_resp = client.get("/api/v1/search?q=FastAPI&source_type=csv")
        assert search_resp.status_code == 200
        search_body = search_resp.json()
        assert search_body["total"] == 1
        assert search_body["results"][0]["title"] == "FastAPI Gateway"

        # Reindex endpoint
        reindex_resp = client.post("/api/v1/search/reindex?recreate_index=true")
        assert reindex_resp.status_code == 200
        assert reindex_resp.json()["indexed_count"] == 2

        # Delete document removes from PostgreSQL and OpenSearch
        del_resp = client.delete(f"/api/v1/documents/{doc_id}")
        assert del_resp.status_code == 204
        assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404
        assert client.get("/api/v1/documents").json()["total"] == 1
