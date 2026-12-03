"""Phase 2 tests: SQLAlchemy models, repositories, transactions, and Alembic migrations."""

import io
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app.database.repositories import (
    DocumentRepository,
    IngestionJobRepository,
    OutboxRepository,
    SourceRepository,
)
from app.database.session import create_db_engine, session_scope


@pytest.fixture()
def migrated_session_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> sessionmaker:
    """Apply real Alembic migrations to an isolated test database and return sessionmaker."""
    db_file = tmp_path / "phase2_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)

    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "sources",
        "ingestion_jobs",
        "documents",
        "document_versions",
        "ingestion_errors",
        "outbox_events",
        "alembic_version",
    }.issubset(tables)

    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_alembic_offline_generates_postgresql_ddl(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify Alembic emits native PostgreSQL UUID and JSONB DDL."""
    monkeypatch.setenv(
        "ALEMBIC_DATABASE_URL",
        "postgresql+psycopg2://postgres:postgres@localhost:5432/data_intelligence",
    )
    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head", sql=True)

    sql_output = capsys.readouterr().out
    assert "CREATE TABLE sources" in sql_output
    assert "CREATE TABLE ingestion_jobs" in sql_output
    assert "CREATE TABLE documents" in sql_output
    assert "CREATE TABLE document_versions" in sql_output
    assert "CREATE TABLE ingestion_errors" in sql_output
    assert "CREATE TABLE outbox_events" in sql_output
    assert "JSONB" in sql_output
    assert "UUID" in sql_output


def test_alembic_downgrade_and_reupgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "downgrade_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)
    alembic_cfg = Config("alembic.ini")

    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    engine = create_db_engine(db_url)
    tables_after_downgrade = set(inspect(engine).get_table_names())
    assert "documents" not in tables_after_downgrade

    command.upgrade(alembic_cfg, "head")
    tables_after_reupgrade = set(inspect(engine).get_table_names())
    assert "documents" in tables_after_reupgrade


def test_source_and_job_crud_with_outbox(migrated_session_factory: sessionmaker) -> None:
    with session_scope(migrated_session_factory) as session:
        source_repo = SourceRepository(session)
        job_repo = IngestionJobRepository(session)
        outbox_repo = OutboxRepository(session)

        source = source_repo.create(
            source_name="Example News",
            source_type="website",
            source_url="https://example.com",
            configuration={"max_pages": 5},
        )
        assert source.id is not None

        job, event = job_repo.create_job_with_outbox(
            source_id=source.id,
            job_type="website_crawl",
            payload={"max_pages": 5},
        )
        assert job.status == "pending"
        assert event.aggregate_id == job.id
        assert event.status == "pending"

        pending = outbox_repo.fetch_pending()
        assert len(pending) == 1
        outbox_repo.mark_published(pending[0])
        assert outbox_repo.fetch_pending() == []

        job_repo.mark_running(job)
        job_repo.update_statistics(
            job,
            total_records=2,
            processed_records=2,
            inserted_records=1,
            failed_records=1,
            statistics={"pages_discovered": 3},
        )
        job_repo.record_error(
            job_id=job.id,
            error_type="HTTPError",
            error_message="404 Not Found",
            document_reference="https://example.com/missing",
        )
        job_repo.mark_completed(job, with_errors=True)

        fetched_job = job_repo.get_by_id(job.id)
        assert fetched_job is not None
        assert fetched_job.status == "completed_with_errors"
        assert fetched_job.statistics["pages_discovered"] == 3
        assert len(job_repo.list_errors(job.id)) == 1


def test_document_dedup_versioning_and_delete(migrated_session_factory: sessionmaker) -> None:
    with session_scope(migrated_session_factory) as session:
        source = SourceRepository(session).create(
            source_name="API Docs",
            source_type="website",
            source_url="https://docs.example.com",
        )
        doc_repo = DocumentRepository(session)

        doc1, action1 = doc_repo.upsert_document(
            source_id=source.id,
            source_type="website",
            source_url="https://docs.example.com/intro",
            title="Intro",
            content="Initial normalized text",
            raw_content="<p>Initial normalized text</p>",
            content_hash="a" * 64,
            content_type="article",
            metadata={"author": "Alice"},
        )
        assert action1 == "inserted"
        assert len(doc_repo.get_versions(doc1.id)) == 1

        # Same URL + same hash -> skipped
        doc2, action2 = doc_repo.upsert_document(
            source_id=source.id,
            source_type="website",
            source_url="https://docs.example.com/intro",
            title="Intro",
            content="Initial normalized text",
            raw_content="<p>Initial normalized text</p>",
            content_hash="a" * 64,
            content_type="article",
            metadata={"author": "Alice"},
        )
        assert action2 == "skipped"
        assert doc2.id == doc1.id

        # Same URL + changed hash -> updated + version 2 created
        doc3, action3 = doc_repo.upsert_document(
            source_id=source.id,
            source_type="website",
            source_url="https://docs.example.com/intro",
            title="Intro Updated",
            content="Updated normalized text",
            raw_content="<p>Updated normalized text</p>",
            content_hash="b" * 64,
            content_type="article",
            metadata={"author": "Alice"},
        )
        assert action3 == "updated"
        assert doc3.id == doc1.id
        versions = doc_repo.get_versions(doc1.id)
        assert [v.version_number for v in versions] == [1, 2]

        # OpenSearch sync state tracking
        unindexed = doc_repo.list_unindexed_documents()
        assert len(unindexed) == 1
        doc_repo.mark_search_indexed([doc1.id])
        assert doc_repo.list_unindexed_documents() == []

        doc_repo.delete(doc1)
        assert doc_repo.get_by_id(doc1.id) is None


def test_transaction_rollback_leaves_no_partial_state(migrated_session_factory: sessionmaker) -> None:
    bad_source_name = f"rollback-{uuid.uuid4()}"
    with pytest.raises(RuntimeError, match="boom"):
        with session_scope(migrated_session_factory) as session:
            SourceRepository(session).create(
                source_name=bad_source_name,
                source_type="csv",
            )
            raise RuntimeError("boom")

    with session_scope(migrated_session_factory) as session:
        assert SourceRepository(session).get_by_name(bad_source_name) is None
