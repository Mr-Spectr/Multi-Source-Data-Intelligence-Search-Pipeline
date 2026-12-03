"""JSON ingestion connector package."""

from app.connectors.json.json_parser import JSONParserConnector, flatten_json

__all__ = ["JSONParserConnector", "flatten_json"]
