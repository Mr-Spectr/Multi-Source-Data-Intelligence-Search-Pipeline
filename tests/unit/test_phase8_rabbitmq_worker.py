"""Phase 8 tests: RabbitMQ topology, outbox relay, retries, DLQ, and worker resilience."""

import json
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import pika
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.database.repositories import (
    DocumentRepository,
    IngestionJobRepository,
    OutboxRepository,
    SourceRepository,
)
from app.database.session import create_db_engine, session_scope
from app.messaging.consumer import NonRetryableMessageError, RabbitMQConsumer
from app.messaging.publisher import RabbitMQPublisher, publish_pending_outbox_events
from app.workers.ingestion_worker import IngestionWorker
from tests.fakes import InMemoryOpenSearchClient, InMemoryRabbitMQBroker


@pytest.fixture()
def db_session_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> sessionmaker:
    db_url = f"sqlite:///{(tmp_path / 'phase8.db').as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_db_engine(db_url)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_outbox_publish_recovery_and_worker_execution(
    db_session_factory: sessionmaker, tmp_path: Path
) -> None:
    broker = InMemoryRabbitMQBroker()
    os_client = InMemoryOpenSearchClient()
    settings = Settings(app_env="test", rabbitmq_max_retries=2)

    json_file = tmp_path / "sample.json"
    json_file.write_text(
        json.dumps([{"title": "RabbitMQ Worker", "summary": "Reliable outbox delivery"}]),
        encoding="utf-8",
    )

    with session_scope(db_session_factory) as session:
        src = SourceRepository(session).create(source_name="Worker JSON", source_type="json")
        job, _ = IngestionJobRepository(session).create_job_with_outbox(
            source_id=src.id,
            job_type="json",
            payload={"file_path": str(json_file)},
        )
        job_id = job.id

    publisher = RabbitMQPublisher(settings=settings, connection_factory=broker.connection_factory)

    # 1. Broker temporarily down -> outbox stays pending with retry_count=1
    broker.fail_publish = True
    with session_scope(db_session_factory) as session:
        pub, fail = publish_pending_outbox_events(session, publisher)
        assert (pub, fail) == (0, 1)
        assert OutboxRepository(session).fetch_pending()[0].retry_count == 1

    # 2. Broker recovers -> outbox publishes persistent message and job transitions to queued
    broker.fail_publish = False
    with session_scope(db_session_factory) as session:
        pub, fail = publish_pending_outbox_events(session, publisher)
        assert (pub, fail) == (1, 0)
        assert IngestionJobRepository(session).get_by_id(job_id).status == "queued"

    assert broker.queues["ingestion.jobs"]["durable"] is True
    assert broker.queues["ingestion.jobs.dlq"]["durable"] is True
    assert len(broker.messages["ingestion.jobs"]) == 1
    _, msg_props = broker.messages["ingestion.jobs"][0]
    assert msg_props.delivery_mode == 2

    # 3. Worker consumes message via RabbitMQConsumer with manual ack
    worker = IngestionWorker(
        session_factory=db_session_factory,
        opensearch_client=os_client,
        settings=settings,
    )
    consumer = RabbitMQConsumer(
        handler=worker.process_job_message,
        settings=settings,
        connection_factory=broker.connection_factory,
    )
    consumer.consume_forever()

    assert len(broker.acked_tags) == 1
    assert not broker.messages["ingestion.jobs"]

    with session_scope(db_session_factory) as session:
        finished_job = IngestionJobRepository(session).get_by_id(job_id)
        assert finished_job.status == "completed"
        assert finished_job.inserted_records == 1
        docs, total = DocumentRepository(session).list_documents()
        assert total == 1
        assert docs[0].search_indexed is True

    # 4. Duplicate redelivery of same job message is idempotent
    worker.process_job_message({"job_id": str(job_id), "file_path": str(json_file)})
    with session_scope(db_session_factory) as session:
        _, total = DocumentRepository(session).list_documents()
        assert total == 1


def test_consumer_retries_and_dlq_routing() -> None:
    broker = InMemoryRabbitMQBroker()
    settings = Settings(app_env="test", rabbitmq_max_retries=2)
    publisher = RabbitMQPublisher(settings=settings, connection_factory=broker.connection_factory)

    attempts = 0

    def always_fail(payload: dict) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("Transient downstream outage")

    publisher.publish({"job_id": str(uuid.uuid4())})
    consumer = RabbitMQConsumer(
        handler=always_fail,
        settings=settings,
        connection_factory=broker.connection_factory,
        max_retries=2,
    )
    consumer.consume_forever()

    # Initial attempt + 2 retries = 3 executions, then routed to DLQ
    assert attempts == 3
    assert len(broker.messages["ingestion.jobs"]) == 0
    assert len(broker.messages["ingestion.jobs.dlq"]) == 1

    # Non-retryable error goes immediately to DLQ without retries
    non_retry_calls = 0

    def non_retryable(payload: dict) -> None:
        nonlocal non_retry_calls
        non_retry_calls += 1
        raise NonRetryableMessageError("Bad schema")

    publisher.publish({"job_id": "invalid"})
    consumer2 = RabbitMQConsumer(
        handler=non_retryable,
        settings=settings,
        connection_factory=broker.connection_factory,
        max_retries=3,
    )
    consumer2.consume_forever()
    assert non_retry_calls == 1
    assert len(broker.messages["ingestion.jobs.dlq"]) == 2


def test_worker_preserves_postgres_when_opensearch_fails(
    db_session_factory: sessionmaker, tmp_path: Path
) -> None:
    broker = InMemoryRabbitMQBroker()
    os_client = InMemoryOpenSearchClient()
    settings = Settings(app_env="test")

    csv_file = tmp_path / "items.csv"
    csv_file.write_text("title,category\nWidget,Hardware\n", encoding="utf-8")

    with session_scope(db_session_factory) as session:
        src = SourceRepository(session).create(source_name="CSV OS Fail", source_type="csv")
        job, _ = IngestionJobRepository(session).create_job_with_outbox(
            source_id=src.id,
            job_type="csv",
            payload={"file_path": str(csv_file)},
        )
        job_id = job.id

    # Force OpenSearch failure on every index call by patching bulk
    def failing_bulk(*args, **kwargs):
        raise RuntimeError("OpenSearch cluster unreachable")

    os_client.bulk = failing_bulk  # type: ignore[method-assign]

    worker = IngestionWorker(
        session_factory=db_session_factory,
        opensearch_client=os_client,
        settings=settings,
    )
    worker.process_job_message({"job_id": str(job_id), "file_path": str(csv_file)})

    with session_scope(db_session_factory) as session:
        job = IngestionJobRepository(session).get_by_id(job_id)
        assert job.status == "completed_with_errors"
        assert job.inserted_records == 1
        docs, total = DocumentRepository(session).list_documents()
        assert total == 1
        assert docs[0].search_indexed is False
        assert "OpenSearch cluster unreachable" in (docs[0].search_index_error or "")
        errs = IngestionJobRepository(session).list_errors(job_id)
        assert errs[0].error_type == "OpenSearchIndexError"
