"""JSON parser supporting nested objects, arrays, flattening, and raw preservation."""

import json
from pathlib import Path
from typing import Any
import uuid

from app.connectors.api.rest_connector import extract_by_path
from app.connectors.base import (
    BaseConnector,
    ConnectorErrorRecord,
    ConnectorResult,
    StandardDocument,
    compute_content_hash,
)


def flatten_json(data: Any, parent_key: str = "", sep: str = ".") -> dict[str, Any]:
    """Flatten nested dicts and primitive/list values into dotted key-value pairs."""
    items: dict[str, Any] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            new_key = f"{parent_key}{sep}{key}" if parent_key else str(key)
            if isinstance(value, dict):
                if value:
                    items.update(flatten_json(value, new_key, sep=sep))
                else:
                    items[new_key] = {}
            elif isinstance(value, list):
                if all(not isinstance(elem, (dict, list)) for elem in value):
                    items[new_key] = ", ".join(str(elem) for elem in value if elem is not None)
                else:
                    for idx, elem in enumerate(value):
                        items.update(flatten_json(elem, f"{new_key}[{idx}]", sep=sep))
            else:
                items[new_key] = value
    elif isinstance(data, list):
        for idx, elem in enumerate(data):
            items.update(flatten_json(elem, f"{parent_key}[{idx}]" if parent_key else f"[{idx}]", sep=sep))
    else:
        key = parent_key or "value"
        items[key] = data
    return items


class JSONParserConnector(BaseConnector):
    """Parse JSON files containing objects, arrays, or nested hierarchies."""

    source_type = "json"

    def __init__(
        self,
        *,
        file_path: str | Path,
        source_id: uuid.UUID,
        source_name: str,
        items_path: str | None = None,
        title_field: str = "title",
        encoding: str = "utf-8",
    ) -> None:
        self.file_path = Path(file_path)
        self.source_id = source_id
        self.source_name = source_name
        self.items_path = items_path
        self.title_field = title_field
        self.encoding = encoding

    def extract(self) -> ConnectorResult:
        result = ConnectorResult(stats={"files_processed": 0, "records_extracted": 0})
        if not self.file_path.exists():
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="FileNotFoundError",
                    error_message=f"JSON file not found: {self.file_path}",
                    document_reference=str(self.file_path),
                )
            )
            return result

        try:
            raw_file_text = self.file_path.read_text(encoding=self.encoding)
            parsed = json.loads(raw_file_text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="MalformedJSONError",
                    error_message=f"Failed parsing JSON '{self.file_path.name}': {exc}",
                    document_reference=self.file_path.name,
                )
            )
            return result

        result.stats["files_processed"] = 1
        target = extract_by_path(parsed, self.items_path) if self.items_path else parsed
        if target is None:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="JSONPathNotFoundError",
                    error_message=f"Path '{self.items_path}' not found in '{self.file_path.name}'",
                    document_reference=self.file_path.name,
                )
            )
            return result

        records = target if isinstance(target, list) else [target]
        for idx, record in enumerate(records):
            record_num = idx + 1
            raw_record_json = json.dumps(record, ensure_ascii=False, indent=2, default=str)
            flat = flatten_json(record)
            non_empty = {k: v for k, v in flat.items() if v is not None and str(v).strip() != ""}

            if not non_empty:
                result.errors.append(
                    ConnectorErrorRecord(
                        error_type="EmptyJSONRecordError",
                        error_message=f"JSON record {record_num} has no non-empty values",
                        document_reference=f"{self.file_path.name}#record={record_num}",
                    )
                )
                continue

            if isinstance(record, dict):
                title_val = (
                    record.get(self.title_field)
                    or record.get("name")
                    or non_empty.get(self.title_field)
                )
                title = str(title_val) if title_val else f"{self.file_path.stem} #{record_num}"
                author = record.get("author")
                published_date = record.get("published_date") or record.get("created_at")
            else:
                title = f"{self.file_path.stem} #{record_num}"
                author = None
                published_date = None

            content = "\n".join(f"{k}: {v}" for k, v in non_empty.items())

            result.documents.append(
                StandardDocument(
                    source_id=self.source_id,
                    source_type="json",
                    source_name=self.source_name,
                    source_url=f"file://{self.file_path.name}#record={record_num}",
                    title=title,
                    content=content,
                    raw_content=raw_record_json,
                    content_type="json_record",
                    content_hash=compute_content_hash(content),
                    metadata={
                        "author": author,
                        "published_date": published_date,
                        "page_number": None,
                        "record_number": record_num,
                        "filename": self.file_path.name,
                        "flattened": non_empty,
                    },
                )
            )
            result.stats["records_extracted"] += 1

        return result
