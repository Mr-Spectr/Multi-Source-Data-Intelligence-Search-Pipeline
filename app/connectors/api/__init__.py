"""REST API ingestion connector package."""

from app.connectors.api.rest_connector import RestApiConnector, extract_by_path

__all__ = ["RestApiConnector", "extract_by_path"]
