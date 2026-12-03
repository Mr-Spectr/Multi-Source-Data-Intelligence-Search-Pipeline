"""Phase 12 tests: verify sample_data fixtures, maintenance scripts, and Docker Compose config."""

from pathlib import Path
import uuid

import yaml

from app.connectors.csv.csv_parser import CSVParserConnector
from app.connectors.json.json_parser import JSONParserConnector
from app.connectors.pdf.pdf_parser import PDFParserConnector
from app.processing.pipeline import DataProcessingPipeline


def test_sample_data_files_ingest_cleanly() -> None:
    sample_dir = Path("sample_data")
    pipeline = DataProcessingPipeline()
    source_id = uuid.uuid4()

    pdf_res = PDFParserConnector(
        file_path=sample_dir / "sample_report.pdf",
        source_id=source_id,
        source_name="Sample PDF",
    ).extract()
    assert not pdf_res.errors
    assert len(pdf_res.documents) == 2
    assert len(pipeline.process_batch(pdf_res.documents).documents) == 2

    csv_res = CSVParserConnector(
        file_path=sample_dir / "sample_metrics.csv",
        source_id=source_id,
        source_name="Sample CSV",
    ).extract()
    assert not csv_res.errors
    assert len(csv_res.documents) == 4
    csv_processed = pipeline.process_batch(csv_res.documents)
    assert len(csv_processed.documents) == 4
    assert "api-team@example.com" in csv_processed.documents[0].metadata["extracted_emails"]

    json_res = JSONParserConnector(
        file_path=sample_dir / "sample_catalog.json",
        source_id=source_id,
        source_name="Sample JSON",
        items_path="records",
    ).extract()
    assert not json_res.errors
    assert len(json_res.documents) == 2
    assert len(pipeline.process_batch(json_res.documents).documents) == 2


def test_docker_compose_and_dockerfile_structure() -> None:
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert set(services.keys()) == {"postgres", "rabbitmq", "opensearch", "api", "worker"}
    for svc_name in ("postgres", "rabbitmq", "opensearch", "api"):
        assert "healthcheck" in services[svc_name]
    assert set(compose["volumes"].keys()) == {
        "postgres_data",
        "rabbitmq_data",
        "opensearch_data",
        "uploads_data",
    }
    dockerfile_text = Path("Dockerfile").read_text(encoding="utf-8")
    assert "uvicorn" in dockerfile_text
    assert "entrypoint.sh" in dockerfile_text
