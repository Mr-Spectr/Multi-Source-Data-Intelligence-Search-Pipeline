"""RabbitMQ consumer with manual acknowledgements, bounded retries, and DLQ routing."""

import json
import time
from typing import Any, Callable

import pika

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.messaging.rabbitmq import RabbitMQTopology, create_rabbitmq_connection, declare_topology

logger = get_logger(__name__)


class NonRetryableMessageError(Exception):
    """Raised for malformed payloads or permanent errors that should go straight to DLQ."""


class RabbitMQConsumer:
    """Consumes ingestion jobs with manual ack/nack, retry headers, and DLQ support."""

    def __init__(
        self,
        *,
        handler: Callable[[dict[str, Any]], None],
        settings: Settings | None = None,
        connection_factory: Callable[[], Any] | None = None,
        max_retries: int | None = None,
        retry_backoff_seconds: float = 0.0,
    ) -> None:
        self.handler = handler
        self.settings = settings or get_settings()
        self.topology = RabbitMQTopology.from_settings(self.settings)
        self._connection_factory = connection_factory or (
            lambda: create_rabbitmq_connection(self.settings)
        )
        self.max_retries = (
            self.settings.rabbitmq_max_retries if max_retries is None else max(0, max_retries)
        )
        self.retry_backoff_seconds = retry_backoff_seconds

    def handle_delivery(
        self,
        channel: Any,
        method: Any,
        properties: Any,
        body: bytes,
    ) -> str:
        """Process a single RabbitMQ delivery and ack, retry, or route to DLQ.

        Returns outcome label ('acked', 'retried', 'dead_lettered') for observability/testing.
        """
        headers = dict(getattr(properties, "headers", None) or {})
        retry_count = int(headers.get("x-retry-count", 0))

        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise NonRetryableMessageError("Message payload must be a JSON object")
        except (UnicodeDecodeError, json.JSONDecodeError, NonRetryableMessageError) as exc:
            logger.error(
                "Malformed message routed to DLQ",
                extra={"component": "rabbitmq_consumer", "event": "dlq_malformed", "error_details": str(exc)},
            )
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return "dead_lettered"

        try:
            self.handler(payload)
        except NonRetryableMessageError as exc:
            logger.error(
                "Non-retryable message failure routed to DLQ",
                extra={
                    "component": "rabbitmq_consumer",
                    "event": "dlq_non_retryable",
                    "job_id": payload.get("job_id"),
                    "error_details": str(exc),
                },
            )
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return "dead_lettered"
        except Exception as exc:
            if retry_count < self.max_retries:
                next_retry = retry_count + 1
                if self.retry_backoff_seconds > 0:
                    time.sleep(self.retry_backoff_seconds * next_retry)
                new_headers = {**headers, "x-retry-count": next_retry, "x-last-error": str(exc)[:500]}
                props = pika.BasicProperties(
                    delivery_mode=2,
                    content_type="application/json",
                    message_id=getattr(properties, "message_id", None),
                    headers=new_headers,
                )
                channel.basic_publish(
                    exchange=self.topology.exchange_name,
                    routing_key=self.topology.routing_key,
                    body=body,
                    properties=props,
                )
                channel.basic_ack(delivery_tag=method.delivery_tag)
                logger.warning(
                    "Message processing failed; requeued for retry",
                    extra={
                        "component": "rabbitmq_consumer",
                        "event": "message_retry",
                        "job_id": payload.get("job_id"),
                        "retry_count": next_retry,
                        "error_details": str(exc),
                    },
                )
                return "retried"

            logger.error(
                "Max retries exceeded; routing message to DLQ",
                extra={
                    "component": "rabbitmq_consumer",
                    "event": "dlq_max_retries",
                    "job_id": payload.get("job_id"),
                    "retry_count": retry_count,
                    "error_details": str(exc),
                },
            )
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return "dead_lettered"

        channel.basic_ack(delivery_tag=method.delivery_tag)
        return "acked"

    def consume_forever(self) -> None:
        """Connect to RabbitMQ and consume ingestion messages continuously."""
        connection = self._connection_factory()
        try:
            channel = connection.channel()
            declare_topology(channel, self.topology)
            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(
                queue=self.topology.queue_name,
                on_message_callback=self.handle_delivery,
                auto_ack=False,
            )
            logger.info(
                "Started RabbitMQ ingestion consumer",
                extra={"component": "rabbitmq_consumer", "event": "consumer_started"},
            )
            channel.start_consuming()
        finally:
            if getattr(connection, "is_open", True):
                connection.close()
