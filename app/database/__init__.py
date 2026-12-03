"""Database layer: SQLAlchemy models, session management, and repositories."""

from app.database.models import (
    Document,
    DocumentVersion,
    IngestionError,
    IngestionJob,
    OutboxEvent,
    Source,
)
from app.database.repositories import (
    DocumentRepository,
    IngestionJobRepository,
    OutboxRepository,
    SourceRepository,
)
from app.database.session import (
    Base,
    check_database_health,
    create_db_engine,
    get_db,
    get_session_factory,
    session_scope,
)

__all__ = [
    "Base",
    "Document",
    "DocumentRepository",
    "DocumentVersion",
    "IngestionError",
    "IngestionJob",
    "IngestionJobRepository",
    "OutboxEvent",
    "OutboxRepository",
    "Source",
    "SourceRepository",
    "check_database_health",
    "create_db_engine",
    "get_db",
    "get_session_factory",
    "session_scope",
]
