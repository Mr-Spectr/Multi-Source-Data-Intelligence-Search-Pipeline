"""FastAPI application entrypoint and health endpoints."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opensearchpy import OpenSearch
from sqlalchemy.orm import Session, sessionmaker

from app import __version__
from app.api.routes import api_v1_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.security import FileValidationError, URLValidationError
from app.database.session import check_database_health, get_session_factory
from app.messaging.publisher import RabbitMQPublisher
from app.search.opensearch_client import check_opensearch_health, create_opensearch_client

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize logging and application resources on startup."""
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    configure_logging(level=settings.log_level, log_format=settings.log_format)
    app.state.settings = settings
    logger.info(
        "Application startup complete",
        extra={
            "component": "fastapi",
            "event": "app_startup",
            "environment": settings.app_env,
        },
    )
    yield
    logger.info(
        "Application shutdown complete",
        extra={"component": "fastapi", "event": "app_shutdown"},
    )


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    opensearch_client: OpenSearch | None = None,
    rabbitmq_publisher: RabbitMQPublisher | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=__version__,
        description="Multi-source data ingestion, processing, storage, and OpenSearch retrieval API.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    if session_factory is not None:
        app.state.session_factory = session_factory
    if opensearch_client is not None:
        app.state.opensearch_client = opensearch_client
    if rabbitmq_publisher is not None:
        app.state.rabbitmq_publisher = rabbitmq_publisher

    app.include_router(api_v1_router)

    @app.exception_handler(URLValidationError)
    async def url_validation_exception_handler(
        request: Request, exc: URLValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "invalid_url",
                "detail": str(exc),
                "path": request.url.path,
            },
        )

    @app.exception_handler(FileValidationError)
    async def file_validation_exception_handler(
        request: Request, exc: FileValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "invalid_file",
                "detail": str(exc),
                "path": request.url.path,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": "validation_error",
                "detail": exc.errors(),
                "path": request.url.path,
            },
        )

    @app.get("/health", tags=["Health"], summary="Application health check")
    def health_check(request: Request) -> dict[str, Any]:
        app_settings: Settings = request.app.state.settings
        factory = getattr(request.app.state, "session_factory", None)
        injected_os = getattr(request.app.state, "opensearch_client", None)

        def _check_db() -> str:
            try:
                if factory is not None:
                    with factory() as sess:
                        return "healthy" if check_database_health(sess) else "unhealthy"
                with get_session_factory()() as sess:
                    return "healthy" if check_database_health(sess) else "unhealthy"
            except Exception:
                return "unreachable"

        def _check_os() -> str:
            try:
                client = injected_os or create_opensearch_client(
                    app_settings, timeout=1, max_retries=0
                )
                return "healthy" if check_opensearch_health(client) else "unreachable"
            except Exception:
                return "unreachable"

        with ThreadPoolExecutor(max_workers=2) as pool:
            db_future = pool.submit(_check_db)
            os_future = pool.submit(_check_os)
            db_status = db_future.result()
            os_status = os_future.result()

        return {
            "status": "ok",
            "app_name": app_settings.app_name,
            "version": __version__,
            "environment": app_settings.app_env,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "checks": {
                "api": "healthy",
                "database": db_status,
                "opensearch": os_status,
                "opensearch_index": app_settings.opensearch_index_name,
                "rabbitmq_queue": app_settings.rabbitmq_queue_name,
            },
        }

    return app


app = create_app()
