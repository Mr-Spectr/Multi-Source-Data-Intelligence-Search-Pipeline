"""Phase 10 E2E tests: complete ingestion and search workflows for all 5 source types."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
import pymupdf
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.database.session import create_db_engine
from app.main import create_app
from app.messaging.consumer import RabbitMQConsumer
from app.messaging.publisher import RabbitMQPublisher
from app.workers.ingestion_worker import IngestionWorker
from tests.fakes import InMemoryOpenSearchClient, InMemoryRabbitMQBroker


def _build_pdf_bytes(pages: list[str], title: str) -> bytes:
    doc = pymupdf.open()
    doc.set_metadata({"title": title, "author": "Platform Team"})
    for text in pages:
        p = doc.new_page()
        p.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_e2e_all_five_sources_dedup_versioning_search_and_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Mutable local HTML site to test initial scrape, duplicate skip, and versioned update
    site_state = {
        "article_text": "Initial intelligence pipeline architecture overview.",
    }

    class _SiteHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/robots.txt":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"User-agent: *\nAllow: /\n")
                return
            if self.path == "/":
                html = (
                    "<html><head><title>E2E Home</title></head>"
                    "<body><h1>Home</h1><p>Welcome to E2E knowledge base.</p>"
                    "<a href='/guide'>Guide</a></body></html>"
                )
            elif self.path == "/guide":
                html = (
                    "<html><head><title>Architecture Guide</title></head>"
                    f"<body><h1>Guide</h1><p>{site_state['article_text']}</p></body></html>"
                )
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

        def log_message(self, format: str, *args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _SiteHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"

    try:
        db_url = f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}"
        monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)
        monkeypatch.setenv("E2E_API_TOKEN", "e2e-secret-token")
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
            allow_private_networks=True,
            log_format="text",
        )
        publisher = RabbitMQPublisher(
            settings=settings, connection_factory=broker.connection_factory
        )

        def api_handler(request: httpx.Request) -> httpx.Response:
            assert request.headers.get("Authorization") == "Bearer e2e-secret-token"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "api-101",
                            "title": "External Telemetry Event",
                            "summary": "Latency telemetry ingested from REST API connector.",
                        }
                    ]
                },
            )

        worker = IngestionWorker(
            session_factory=session_factory,
            opensearch_client=os_client,
            settings=settings,
            api_transport=httpx.MockTransport(api_handler),
        )
        consumer = RabbitMQConsumer(
            handler=worker.process_job_message,
            settings=settings,
            connection_factory=broker.connection_factory,
        )

        app = create_app(
            settings=settings,
            session_factory=session_factory,
            opensearch_client=os_client,
            rabbitmq_publisher=publisher,
        )

        with TestClient(app) as client:
            # 1. Website source registration + crawl job
            web_src = client.post(
                "/api/v1/sources",
                json={
                    "source_name": "E2E Website",
                    "source_type": "website",
                    "source_url": f"{base_url}/",
                    "configuration": {
                        "mode": "crawl",
                        "max_pages": 5,
                        "max_depth": 1,
                        "download_delay": 0.0,
                        "allow_private_networks": True,
                    },
                },
            ).json()
            web_job = client.post(
                "/api/v1/ingestion/start", json={"source_id": web_src["id"]}
            ).json()

            # 2. REST API source registration + job
            api_src = client.post(
                "/api/v1/sources",
                json={
                    "source_name": "E2E REST API",
                    "source_type": "api",
                    "source_url": f"{base_url}/api/events",
                    "configuration": {
                        "auth_type": "bearer",
                        "auth_env_var": "E2E_API_TOKEN",
                        "items_path": "items",
                        "content_field": "summary",
                        "allow_private_networks": True,
                    },
                },
            ).json()
            api_job = client.post(
                "/api/v1/ingestion/start", json={"source_id": api_src["id"]}
            ).json()

            # 3. PDF upload
            pdf_bytes = _build_pdf_bytes(
                ["Quarterly telemetry and intelligence report page one."],
                title="E2E PDF Report",
            )
            pdf_job = client.post(
                "/api/v1/ingestion/upload",
                files={"file": ("report.pdf", pdf_bytes, "application/pdf")},
                data={"source_name": "E2E PDF Source"},
            ).json()

            # 4. CSV upload
            csv_job = client.post(
                "/api/v1/ingestion/upload",
                files={
                    "file": (
                        "services.csv",
                        b"title,description\nTelemetry Collector,Collects distributed metrics\n",
                        "text/csv",
                    )
                },
                data={"source_name": "E2E CSV Source"},
            ).json()

            # 5. JSON upload
            json_job = client.post(
                "/api/v1/ingestion/upload",
                files={
                    "file": (
                        "config.json",
                        json.dumps(
                            {
                                "title": "Telemetry Schema",
                                "nested": {"engine": "opensearch", "broker": "rabbitmq"},
                            }
                        ).encode("utf-8"),
                        "application/json",
                    )
                },
                data={"source_name": "E2E JSON Source"},
            ).json()

            # Process all 5 queued jobs through RabbitMQ worker
            consumer.consume_forever()

            for j_id in (
                web_job["job_id"],
                api_job["job_id"],
                pdf_job["job_id"],
                csv_job["job_id"],
                json_job["job_id"],
            ):
                job_status = client.get(f"/api/v1/ingestion/jobs/{j_id}").json()
                assert job_status["status"] == "completed"
                assert job_status["inserted_records"] >= 1

            # Cross-source search finds matches from all 5 sources
            all_docs = client.get("/api/v1/documents").json()
            assert all_docs["total"] == 6  # 2 web pages + 1 api + 1 pdf + 1 csv + 1 json

            search_res = client.get("/api/v1/search?q=telemetry").json()
            assert search_res["total"] == 4  # api, pdf, csv, json all contain telemetry
            found_types = {hit["source_type"] for hit in search_res["results"]}
            assert {"api", "pdf", "csv", "json"}.issubset(found_types)

            web_search = client.get("/api/v1/search?q=architecture&source_type=website").json()
            assert web_search["total"] == 1
            assert web_search["results"][0]["source_url"] == f"{base_url}/guide"

            # Re-run website job without changes -> skipped as duplicates
            dup_job = client.post(
                "/api/v1/ingestion/start", json={"source_id": web_src["id"]}
            ).json()
            consumer.consume_forever()
            dup_status = client.get(f"/api/v1/ingestion/jobs/{dup_job['job_id']}").json()
            assert dup_status["skipped_records"] == 2
            assert dup_status["inserted_records"] == 0

            # Update website content and re-run -> 1 updated, 1 skipped, new document version!
            site_state["article_text"] = "Updated intelligence pipeline architecture v2 with vectorless search."
            upd_job = client.post(
                "/api/v1/ingestion/start", json={"source_id": web_src["id"]}
            ).json()
            consumer.consume_forever()
            upd_status = client.get(f"/api/v1/ingestion/jobs/{upd_job['job_id']}").json()
            assert upd_status["updated_records"] == 1
            assert upd_status["skipped_records"] == 1

            guide_doc_id = web_search["results"][0]["document_id"]
            guide_detail = client.get(f"/api/v1/documents/{guide_doc_id}").json()
            assert len(guide_detail["versions"]) == 2
            assert "vectorless" in guide_detail["content"]

            v2_search = client.get("/api/v1/search?q=vectorless").json()
            assert v2_search["total"] == 1

        # Simulate service restart with fresh FastAPI app against persisted DB and index
        restarted_app = create_app(
            settings=settings,
            session_factory=session_factory,
            opensearch_client=os_client,
            rabbitmq_publisher=publisher,
        )
        with TestClient(restarted_app) as client2:
            assert client2.get("/api/v1/documents").json()["total"] == 6
            assert client2.get("/api/v1/search?q=vectorless").json()["total"] == 1
    finally:
        server.shutdown()
        server.server_close()
