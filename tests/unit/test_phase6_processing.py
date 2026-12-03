"""Phase 6 tests: cleaning, normalization, regex, validation, deduplication, and hashing."""

import uuid

from app.connectors.base import StandardDocument
from app.processing.cleaner import TextCleaner
from app.processing.normalizer import (
    extract_emails,
    normalize_date_string,
    normalize_field_name,
    normalize_url,
)
from app.processing.pipeline import DataProcessingPipeline
from app.processing.validator import DocumentValidator


def test_text_cleaner_preserves_meaningful_content() -> None:
    cleaner = TextCleaner()
    raw = (
        "<div><h1>Title</h1>\x00\x07\n"
        "<p>Hello   world\tfrom   pipeline.</p>\n"
        "Accept All Cookies\n"
        "<script>alert(1)</script>\n\n\n\n"
        "<p>Second   paragraph.</p></div>"
    )
    cleaned = cleaner.clean(raw)
    assert "alert(1)" not in cleaned
    assert "Accept All Cookies" not in cleaned
    assert "\x00" not in cleaned
    assert "Title" in cleaned
    assert "Hello world from pipeline." in cleaned
    assert "Second paragraph." in cleaned


def test_normalizer_and_regex_utilities() -> None:
    assert normalize_field_name("Published Date (UTC)!") == "published_date_utc"
    assert (
        normalize_url("HTTPS://Example.COM:443/docs/?b=2&a=1#frag")
        == "https://example.com/docs?a=1&b=2"
    )
    assert normalize_date_string("D:20261203123045") == "2026-12-03T12:30:45Z"
    assert normalize_date_string("2026-12-01") == "2026-12-01T00:00:00"
    assert extract_emails("Contact Alice@Example.com or bob@example.org; alice@example.com") == [
        "alice@example.com",
        "bob@example.org",
    ]


def test_validator_catches_invalid_records() -> None:
    validator = DocumentValidator()
    bad_doc = StandardDocument(
        source_id=uuid.uuid4(),
        source_type="website",
        source_name=" ",
        source_url="ftp://invalid.example.com/doc",
        content="   ",
        content_hash="short",
    )
    errors = validator.validate(bad_doc)
    assert any("source_name" in e for e in errors)
    assert any("content length" in e for e in errors)
    assert any("content_hash" in e for e in errors)
    assert any("source_url" in e for e in errors)


def test_pipeline_repeatability_dedup_and_raw_preservation() -> None:
    source_id = uuid.uuid4()
    pipeline = DataProcessingPipeline()

    doc1 = StandardDocument(
        source_id=source_id,
        source_type="website",
        source_name="News",
        source_url="https://Example.COM/article/?z=2&a=1#top",
        title="  <b>Breaking   News</b>  ",
        content="<p>Pipeline   update\x01 contact editor@example.com</p>",
        raw_content="<p>Pipeline   update\x01 contact editor@example.com</p>",
        content_type="Web Article",
        metadata={"Published Date": "2026-12-02", "Author": "  Jane Doe  "},
    )
    doc1_dup_url = doc1.model_copy(
        update={
            "document_id": uuid.uuid4(),
            "source_url": "https://example.com/article?a=1&z=2",
        }
    )
    doc_invalid = StandardDocument(
        source_id=source_id,
        source_type="website",
        source_name="News",
        source_url="https://example.com/empty",
        content="<script>only script</script>",
    )

    res1 = pipeline.process_batch([doc1, doc1_dup_url, doc_invalid])
    res2 = pipeline.process_batch([doc1])

    assert len(res1.documents) == 1
    assert res1.duplicate_count == 1
    assert len(res1.errors) == 1

    processed = res1.documents[0]
    assert processed.title == "Breaking News"
    assert processed.content == "Pipeline update contact editor@example.com"
    assert processed.raw_content == "<p>Pipeline   update\x01 contact editor@example.com</p>"
    assert processed.source_url == "https://example.com/article?a=1&z=2"
    assert processed.content_type == "web_article"
    assert processed.metadata["author"] == "Jane Doe"
    assert processed.metadata["extracted_emails"] == ["editor@example.com"]
    # Repeatable deterministic ID and content hash
    assert processed.content_hash == res2.documents[0].content_hash
    assert processed.document_id == res2.documents[0].document_id
