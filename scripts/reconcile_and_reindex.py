"""Operational script to relay pending outbox events and reconcile OpenSearch from PostgreSQL."""

import argparse

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.database.session import get_session_factory, session_scope
from app.messaging.publisher import RabbitMQPublisher, publish_pending_outbox_events
from app.search.index_manager import OpenSearchIndexManager
from app.search.opensearch_client import create_opensearch_client

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Relay outbox events and reconcile/reindex OpenSearch from PostgreSQL."
    )
    parser.add_argument(
        "--recreate-index",
        action="store_true",
        help="Delete and recreate the OpenSearch index before full re-indexing.",
    )
    parser.add_argument(
        "--full-reindex",
        action="store_true",
        help="Re-index all documents from PostgreSQL instead of only unindexed documents.",
    )
    parser.add_argument(
        "--skip-outbox",
        action="store_true",
        help="Skip publishing pending outbox events to RabbitMQ.",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(level=settings.log_level, log_format=settings.log_format)

    session_factory = get_session_factory()
    os_client = create_opensearch_client(settings)
    index_manager = OpenSearchIndexManager(os_client, index_name=settings.opensearch_index_name)

    with session_scope(session_factory) as session:
        if not args.skip_outbox:
            publisher = RabbitMQPublisher(settings=settings)
            published, failed = publish_pending_outbox_events(session, publisher)
            logger.info(
                "Outbox relay completed",
                extra={"component": "maintenance", "published": published, "failed": failed},
            )

        if args.full_reindex or args.recreate_index:
            res = index_manager.reindex_all_from_postgres(
                session, recreate_index=args.recreate_index, refresh=True
            )
        else:
            res = index_manager.reconcile_unindexed(session, refresh=True)

        logger.info(
            "OpenSearch synchronization completed",
            extra={
                "component": "maintenance",
                "indexed": len(res.succeeded_ids),
                "failed": len(res.failed_items),
            },
        )


if __name__ == "__main__":
    main()
