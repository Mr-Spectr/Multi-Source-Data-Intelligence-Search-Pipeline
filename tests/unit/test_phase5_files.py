"""Phase 5 tests: PDF, CSV, and JSON file connectors."""

from pathlib import Path
import uuid

import pymupdf

from app.connectors.csv.csv_parser import CSVParserConnector
from app.connectors.json.json_parser import JSONParserConnector
from app.connectors.pdf.pdf_parser import PDFParserConnector


def test_pdf_valid_multipage_empty_and_malformed(tmp_path: Path) -> None:
    source_id = uuid.uuid4()

    # Valid multi-page PDF with one blank middle page
    valid_pdf = tmp_path / "report.pdf"
    doc = pymupdf.open()
    doc.set_metadata({"title": "Annual Intelligence Report", "author": "Research Desk"})
    page1 = doc.new_page()
    page1.insert_text((72, 72), "Page one executive summary on search pipelines.")
    doc.new_page()  # empty page 2
    page3 = doc.new_page()
    page3.insert_text((72, 72), "Page three architecture details and benchmarks.")
    doc.save(valid_pdf)
    doc.close()

    res = PDFParserConnector(
        file_path=valid_pdf, source_id=source_id, source_name="PDF Repo"
    ).extract()
    assert not res.errors
    assert res.stats["total_pages"] == 3
    assert res.stats["empty_pages"] == 1
    assert res.stats["extracted_pages"] == 2
    assert len(res.documents) == 2
    assert res.documents[0].metadata["page_number"] == 1
    assert res.documents[1].metadata["page_number"] == 3
    assert res.documents[0].metadata["author"] == "Research Desk"
    assert "Annual Intelligence Report" in (res.documents[0].title or "")

    # Completely empty PDF (1 blank page)
    empty_pdf = tmp_path / "empty.pdf"
    edoc = pymupdf.open()
    edoc.new_page()
    edoc.save(empty_pdf)
    edoc.close()
    empty_res = PDFParserConnector(
        file_path=empty_pdf, source_id=source_id, source_name="Empty PDF"
    ).extract()
    assert not empty_res.documents
    assert empty_res.errors[0].error_type == "EmptyPDFError"

    # Malformed PDF
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"not a valid pdf file content")
    bad_res = PDFParserConnector(
        file_path=bad_pdf, source_id=source_id, source_name="Bad PDF"
    ).extract()
    assert not bad_res.documents
    assert bad_res.errors[0].error_type == "MalformedPDFError"


def test_csv_valid_missing_types_encoding_and_delimiter(tmp_path: Path) -> None:
    source_id = uuid.uuid4()

    # Valid CSV with messy headers, missing values, mixed types
    csv_file = tmp_path / "metrics.csv"
    csv_file.write_text(
        "Item Title;Total Count;Notes\n"
        "Gateway Service;42;Healthy\n"
        "Worker Node;not_a_number;\n"
        ";;\n",
        encoding="utf-8",
    )

    res = CSVParserConnector(
        file_path=csv_file,
        source_id=source_id,
        source_name="Metrics CSV",
        delimiter=";",
        title_column="Item Title",
    ).extract()
    assert len(res.documents) == 2
    assert len(res.errors) == 1
    assert res.errors[0].error_type == "EmptyRowValidationError"
    assert res.documents[0].title == "Gateway Service"
    assert res.documents[0].metadata["columns"] == ["item_title", "total_count", "notes"]
    assert res.documents[1].metadata["record"]["notes"] is None

    # Latin-1 encoded CSV
    latin_csv = tmp_path / "latin.csv"
    latin_csv.write_bytes("title,city\nCaf\xe9,Z\xfcrich\n".encode("latin-1"))
    latin_res = CSVParserConnector(
        file_path=latin_csv,
        source_id=source_id,
        source_name="Latin CSV",
        encoding="latin-1",
    ).extract()
    assert not latin_res.errors
    assert len(latin_res.documents) == 1
    assert "Café" in latin_res.documents[0].content


def test_json_nested_arrays_and_malformed(tmp_path: Path) -> None:
    source_id = uuid.uuid4()

    # Nested array JSON
    nested_json = tmp_path / "catalog.json"
    nested_json.write_text(
        """{
            "records": [
                {
                    "title": "Pipeline Engine",
                    "author": "Engineering",
                    "specs": {"language": "Python", "tags": ["fastapi", "opensearch"]}
                },
                {
                    "title": "Message Broker",
                    "specs": {"language": "Erlang", "queues": [{"name": "jobs"}]}
                }
            ]
        }""",
        encoding="utf-8",
    )
    res = JSONParserConnector(
        file_path=nested_json,
        source_id=source_id,
        source_name="Catalog JSON",
        items_path="records",
    ).extract()
    assert not res.errors
    assert len(res.documents) == 2
    assert "specs.language: Python" in res.documents[0].content
    assert "specs.tags: fastapi, opensearch" in res.documents[0].content
    assert "specs.queues[0].name: jobs" in res.documents[1].content
    assert res.documents[0].raw_content is not None

    # Malformed JSON
    bad_json = tmp_path / "broken.json"
    bad_json.write_text("{invalid json", encoding="utf-8")
    bad_res = JSONParserConnector(
        file_path=bad_json, source_id=source_id, source_name="Broken JSON"
    ).extract()
    assert not bad_res.documents
    assert bad_res.errors[0].error_type == "MalformedJSONError"
