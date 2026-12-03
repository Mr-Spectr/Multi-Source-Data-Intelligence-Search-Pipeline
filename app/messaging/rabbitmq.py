"""RabbitMQ connection management and durable exchange/queue/DLQ declarations."""

from dataclasses import dataclass
from typing import Any

import pika

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class RabbitMQTopology:
    """Queue and exchange names for asynchronous ingestion jobs."""

    exchange_name: str
    queue_name: str
    routing_key: str
    dlx_name: str
    dlq_name: str
    dlq_routing_key: str

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "RabbitMQTopology":
        cfg = settings or get_settings()
        return cls(
            exchange_name=cfg.rabbitmq_exchange_name,
            queue_name=cfg.rabbitmq_queue_name,
            routing_key=cfg.rabbitmq_queue_name,
            dlx_name=f"{cfg.rabbitmq_exchange_name}.dlx",
            dlq_name=cfg.rabbitmq_dlq_name,
            dlq_routing_key=cfg.rabbitmq_dlq_name,
        )


def create_rabbitmq_connection(settings: Settings | None = None) -> pika.BlockingConnection:
    """Create a Pika BlockingConnection from application settings."""
    cfg = settings or get_settings()
    params = pika.URLParameters(cfg.rabbitmq_url)
    params.heartbeat = 60
    params.blocked_connection_timeout = 30
    return pika.BlockingConnection(params)


def declare_topology(channel: Any, topology: RabbitMQTopology) -> None:
    """Declare durable exchanges, main ingestion queue, and dead-letter queue."""
    channel.exchange_declare(
        exchange=topology.dlx_name,
        exchange_type="direct",
        durable=True,
    )
    channel.queue_declare(queue=topology.dlq_name, durable=True)
    channel.queue_bind(
        queue=topology.dlq_name,
        exchange=topology.dlx_name,
        routing_key=topology.dlq_routing_key,
    )

    channel.exchange_declare(
        exchange=topology.exchange_name,
        exchange_type="direct",
        durable=True,
    )
    channel.queue_declare(
        queue=topology.queue_name,
        durable=True,
        arguments={
            "x-dead-letter-exchange": topology.dlx_name,
            "x-dead-letter-routing-key": topology.dlq_routing_key,
        },
    )
    channel.queue_bind(
        queue=topology.queue_name,
        exchange=topology.exchange_name,
        routing_key=topology.routing_key,
    )
