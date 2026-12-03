"""Phase 7 tests: OpenSearch index mappings, bulk indexing, recovery, search, and re-indexing."""

from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy.orm import sessionmaker

from app.database.repositories import DocumentRepository, SourceRepository
from app.database.session import create_db_engine, session_scope
from app.search.index_manager import DOCUMENT_INDEX_MAPPINGS, OpenSearchIndexManager
from app.search.search_service import SearchService
from tests.fakes import InMemoryOpenSearchClient


@pytest.fixture()
def db_session_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> sessionmaker:
    db_url = f"sqlite:///{(tmp_path / 'os_phase7.db').as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_db_engine(db_url)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_opensearch_index_mappings_and_crud(db_session_factory: sessionmaker) -> None:
    os_client = InMemoryOpenSearchClient()
    manager = OpenSearchIndexManager(os_client, index_name="data_intelligence_documents")

    assert manager.ensure_index() is True
    assert manager.ensure_index() is False
    props = DOCUMENT_INDEX_MAPPINGS["mappings"]["properties"]
    assert {"document_id", "title", "content", "source_type", "source_url", "content_type", "metadata"}.issubset(
        props.keys()
    )

    with session_scope(db_session_factory) as session:
        source = SourceRepository(session).create(source_name="OS Test", source_type="website")
        doc_repo = DocumentRepository(session)
        doc, _ = doc_repo.upsert_document(
            source_id=source.id,
            source_type="website",
            source_url="https://example.com/os-1",
            title="OpenSearch Indexing Guide",
            content="Full text search powered by OpenSearch mappings and analyzers.",
            raw_content="<p>Full text search</p>",
            content_hash="1" * 64,
            content_type="article",
            metadata={"author": "Search Team"},
        )
        manager.index_document(doc, session=session, refresh=True)
        assert doc.search_indexed is True

        search_svc = SearchService(os_client, index_name="data_intelligence_documents")
        res = search_svc.search(q="OpenSearch")
        assert res["total"] == 1
        assert res["results"][0]["document_id"] == str(doc.id)
        assert "<mark>OpenSearch</mark>" in res["results"][0]["highlights"]["title"][0]

        manager.delete_document(doc.id, refresh=True)
        assert search_svc.search(q="OpenSearch")["total"] == 0


def test_bulk_partial_failure_recovery_and_reindex(db_session_factory: sessionmaker) -> None:
    os_client = InMemoryOpenSearchClient()
    manager = OpenSearchIndexManager(os_client, index_name="data_intelligence_documents")
    search_svc = SearchService(os_client, index_name="data_intelligence_documents")

    with session_scope(db_session_factory) as session:
        src_web = SourceRepository(session).create(source_name="Web Src", source_type="website")
        src_pdf = SourceRepository(session).create(source_name="PDF Src", source_type="pdf")
        doc_repo = DocumentRepository(session)

        d1, _ = doc_repo.upsert_document(
            source_id=src_web.id,
            source_type="website",
            source_url="https://example.com/a",
            title="Alpha Architecture",
            content="Distributed search architecture using RabbitMQ and OpenSearch.",
            raw_content=None,
            content_hash="a" * 64,
            content_type="article",
            metadata={"tag": "arch"},
        )
        d2, _ = doc_repo.upsert_document(
            source_id=src_pdf.id,
            source_type="pdf",
            source_url="file://guide.pdf#page=1",
            title="Beta Manual",
            content="Distributed pipeline manual with PostgreSQL authoritative storage.",
            raw_content=None,
            content_hash="b" * 64,
            content_type="pdf_page",
            metadata={"page_number": 1},
        )
        d3, _ = doc_repo.upsert_document(
            source_id=src_pdf.id,
            source_type="pdf",
            source_url="file://guide.pdf#page=2",
            title="Gamma Appendix",
            content="Distributed recovery procedures for search indexing failures.",
            raw_content=None,
            content_hash="c" * 64,
            content_type="pdf_page",
            metadata={"page_number": 2},
        )

        # Simulate partial bulk failure on d2
        os_client.fail_ids.add(str(d2.id))
        bulk_res = manager.bulk_index_documents([d1, d2, d3], session=session, refresh=True)
        assert len(bulk_res.succeeded_ids) == 2
        assert len(bulk_res.failed_items) == 1
        assert d1.search_indexed is True
        assert d2.search_indexed is False
        assert d2.search_index_error is not None

        # Recover failed document
        os_client.fail_ids.clear()
        reconcile_res = manager.reconcile_unindexed(session, refresh=True)
        assert reconcile_res.succeeded_ids == [d2.id]
        assert d2.search_indexed is True

        # Filtering and pagination
        filtered = search_svc.search(q="Distributed", source_type="pdf", page=1, page_size=1)
        assert filtered["total"] == 2
        assert len(filtered["results"]) == 1
        assert filtered["results"][0]["source_type"] == "pdf"

        # Wipe index and rebuild from PostgreSQL
        os_client.indices.delete("data_intelligence_documents")
        assert search_svc.search(q="Distributed")["total"] == 0
        reindex_res = manager.reindex_all_from_postgres(session, recreate_index=True, refresh=True)
        assert len(reindex_res.succeeded_ids) == 3
        assert search_svc.search(q="Distributed")["total"] == 3
