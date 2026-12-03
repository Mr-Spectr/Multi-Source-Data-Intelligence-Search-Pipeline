"""Persistent RabbitMQ publisher and transactional outbox relay."""

import json
from typing import Any, Callable
import uuid

import pika
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.database.repositories import IngestionJobRepository, OutboxRepository
from app.messaging.rabbitmq import RabbitMQTopology, create_rabbitmq_connection, declare_topology

logger = get_logger(__name__)


class RabbitMQPublisher:
    """Publishes durable persistent JSON messages to RabbitMQ with confirms."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        connection_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.topology = RabbitMQTopology.from_settings(self.settings)
        self._connection_factory = connection_factory or (
            lambda: create_rabbitmq_connection(self.settings)
        )

    def publish(
        self,
        message: dict[str, Any],
        *,
        message_id: str | None = None,
        headers: dict[str, Any] | None = None,
    ) -> None:
        """Declare topology and publish a persistent message with delivery confirmation."""
        connection = self._connection_factory()
        try:
            channel = connection.channel()
            declare_topology(channel, self.topology)
            if hasattr(channel, "confirm_delivery"):
                channel.confirm_delivery()

            body = json.dumps(message, default=str).encode("utf-8")
            props = pika.BasicProperties(
                delivery_mode=2,
                content_type="application/json",
                message_id=message_id or str(uuid.uuid4()),
                headers=headers or {},
            )
            channel.basic_publish(
                exchange=self.topology.exchange_name,
                routing_key=self.topology.routing_key,
                body=body,
                properties=props,
                mandatory=True,
            )
        finally:
            if getattr(connection, "is_open", True):
                connection.close()


def publish_pending_outbox_events(
    session: Session,
    publisher: RabbitMQPublisher,
    *,
    limit: int = 50,
) -> tuple[int, int]:
    """Publish pending outbox events to RabbitMQ and update DB outbox/job state."""
    outbox_repo = OutboxRepository(session)
    job_repo = IngestionJobRepository(session)
    pending = outbox_repo.fetch_pending(limit=limit)

    published_count = 0
    failed_count = 0

    for event in pending:
        try:
            publisher.publish(event.payload, message_id=str(event.id))
            outbox_repo.mark_published(event)
            job = job_repo.get_by_id(event.aggregate_id)
            if job is not None and job.status == "pending":
                job_repo.mark_queued(job)
            published_count += 1
        except Exception as exc:
            logger.warning(
                "Outbox event publish failed",
                extra={
                    "component": "outbox_relay",
                    "event": "outbox_publish_failed",
                    "job_id": str(event.aggregate_id),
                    "error_details": str(exc),
                },
            )
            outbox_repo.mark_failed(event, str(exc))
            failed_count += 1

    return published_count, failed_count
