"""OpenSearch client factory and health check helpers."""

from opensearchpy import OpenSearch

from app.core.config import Settings, get_settings


def create_opensearch_client(
    settings: Settings | None = None,
    *,
    timeout: int | None = None,
    max_retries: int | None = None,
) -> OpenSearch:
    """Create a configured OpenSearch client from application settings."""
    cfg = settings or get_settings()
    http_auth = (
        (cfg.opensearch_user, cfg.opensearch_password)
        if cfg.opensearch_user and cfg.opensearch_password
        else None
    )
    return OpenSearch(
        hosts=[{"host": cfg.opensearch_host, "port": cfg.opensearch_port}],
        http_auth=http_auth,
        use_ssl=cfg.opensearch_use_ssl,
        verify_certs=cfg.opensearch_verify_certs,
        ssl_show_warn=False,
        timeout=cfg.request_timeout_seconds if timeout is None else timeout,
        max_retries=cfg.max_retries if max_retries is None else max_retries,
        retry_on_timeout=True,
    )


def check_opensearch_health(client: OpenSearch) -> bool:
    """Return True if OpenSearch responds cleanly to ping."""
    try:
        if hasattr(client, "options"):
            return bool(client.options(max_retries=0, request_timeout=1).ping())
        return bool(client.ping())
    except Exception:
        return False
