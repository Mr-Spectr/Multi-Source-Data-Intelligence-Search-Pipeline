"""SQLAlchemy engine, declarative base, and session management."""

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, MetaData, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base with deterministic constraint naming for Alembic."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def create_db_engine(database_url: str | None = None, *, echo: bool = False) -> Engine:
    """Create a SQLAlchemy engine configured for PostgreSQL (or explicit test URL)."""
    url = database_url or get_settings().database_url
    kwargs: dict = {"echo": echo, "future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
    return create_engine(url, **kwargs)


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine(database_url: str | None = None) -> Engine:
    """Return cached default Engine or create one for the configured database URL."""
    global _engine
    if database_url is not None:
        return create_db_engine(database_url)
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    """Return sessionmaker bound to the configured Engine."""
    global _session_factory
    if database_url is not None:
        engine = create_db_engine(database_url)
        return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def reset_db_globals() -> None:
    """Dispose cached engine/sessionmaker (useful in tests)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    """Provide a transactional scope around a series of database operations."""
    session_cls = factory or get_session_factory()
    session = session_cls()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a managed database session."""
    session_cls = get_session_factory()
    session = session_cls()
    try:
        yield session
    finally:
        session.close()


def check_database_health(session: Session) -> bool:
    """Execute a lightweight query to confirm database connectivity."""
    result = session.execute(text("SELECT 1")).scalar()
    return result == 1
