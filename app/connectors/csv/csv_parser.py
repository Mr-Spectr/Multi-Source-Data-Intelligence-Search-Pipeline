"""CSV parser using Pandas with column normalization, encoding support, and validation."""

import json
from pathlib import Path
import re
from typing import Any
import uuid

import pandas as pd

from app.connectors.base import (
    BaseConnector,
    ConnectorErrorRecord,
    ConnectorResult,
    StandardDocument,
    compute_content_hash,
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def normalize_column_name(name: Any) -> str:
    """Normalize arbitrary CSV column header into clean snake_case."""
    raw = str(name).strip().lower()
    normalized = _NON_ALNUM_RE.sub("_", raw).strip("_")
    return normalized or "column"


def _deduplicate_columns(columns: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    unique_cols: list[str] = []
    for col in columns:
        if col not in counts:
            counts[col] = 0
            unique_cols.append(col)
        else:
            counts[col] += 1
            unique_cols.append(f"{col}_{counts[col]}")
    return unique_cols


class CSVParserConnector(BaseConnector):
    """Parse CSV files via Pandas into standardized row documents."""

    source_type = "csv"

    def __init__(
        self,
        *,
        file_path: str | Path,
        source_id: uuid.UUID,
        source_name: str,
        encoding: str | None = "utf-8",
        delimiter: str = ",",
        title_column: str | None = None,
        content_columns: list[str] | None = None,
    ) -> None:
        self.file_path = Path(file_path)
        self.source_id = source_id
        self.source_name = source_name
        self.encoding = encoding
        self.delimiter = delimiter
        self.title_column = normalize_column_name(title_column) if title_column else None
        self.content_columns = (
            [normalize_column_name(c) for c in content_columns] if content_columns else None
        )

    def _read_dataframe(self) -> tuple[pd.DataFrame, str]:
        encodings_to_try = (
            [self.encoding] if self.encoding else ["utf-8", "utf-8-sig", "latin-1", "cp1252"]
        )
        last_err: Exception | None = None
        for enc in encodings_to_try:
            try:
                df = pd.read_csv(
                    self.file_path,
                    encoding=enc,
                    sep=self.delimiter,
                    dtype=object,
                    keep_default_na=True,
                )
                return df, enc
            except UnicodeDecodeError as exc:
                last_err = exc
                continue
        assert last_err is not None
        raise last_err

    def extract(self) -> ConnectorResult:
        result = ConnectorResult(stats={"files_processed": 0, "rows_total": 0, "rows_extracted": 0})
        if not self.file_path.exists():
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="FileNotFoundError",
                    error_message=f"CSV file not found: {self.file_path}",
                    document_reference=str(self.file_path),
                )
            )
            return result

        try:
            df, used_encoding = self._read_dataframe()
        except Exception as exc:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="MalformedCSVError",
                    error_message=f"Failed parsing CSV '{self.file_path.name}': {exc}",
                    document_reference=self.file_path.name,
                )
            )
            return result

        result.stats["files_processed"] = 1
        if df.empty and len(df.columns) == 0:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="EmptyCSVError",
                    error_message=f"CSV file '{self.file_path.name}' is empty",
                    document_reference=self.file_path.name,
                )
            )
            return result

        raw_columns = [str(c) for c in df.columns]
        norm_columns = _deduplicate_columns([normalize_column_name(c) for c in raw_columns])
        df.columns = norm_columns
        result.stats["rows_total"] = len(df)
        result.stats["encoding"] = used_encoding

        for row_idx, row in df.iterrows():
            row_number = int(row_idx) + 1
            cleaned_row: dict[str, Any] = {}
            for col in norm_columns:
                val = row[col]
                if pd.isna(val):
                    cleaned_row[col] = None
                else:
                    cleaned_row[col] = str(val).strip() if isinstance(val, str) else val

            non_null_items = {k: v for k, v in cleaned_row.items() if v is not None and str(v).strip() != ""}
            if not non_null_items:
                result.errors.append(
                    ConnectorErrorRecord(
                        error_type="EmptyRowValidationError",
                        error_message=f"Row {row_number} contains no non-empty values",
                        document_reference=f"{self.file_path.name}#row={row_number}",
                    )
                )
                continue

            if self.title_column and non_null_items.get(self.title_column):
                title = str(non_null_items[self.title_column])
            else:
                title = (
                    str(non_null_items.get("title") or non_null_items.get("name") or "")
                    or f"{self.file_path.stem} row {row_number}"
                )

            target_cols = self.content_columns or list(non_null_items.keys())
            content_lines = [
                f"{col}: {non_null_items[col]}"
                for col in target_cols
                if col in non_null_items
            ]
            content = "\n".join(content_lines)
            raw_json = json.dumps(cleaned_row, ensure_ascii=False, default=str)

            result.documents.append(
                StandardDocument(
                    source_id=self.source_id,
                    source_type="csv",
                    source_name=self.source_name,
                    source_url=f"file://{self.file_path.name}#row={row_number}",
                    title=title,
                    content=content,
                    raw_content=raw_json,
                    content_type="tabular_record",
                    content_hash=compute_content_hash(content),
                    metadata={
                        "author": None,
                        "published_date": None,
                        "page_number": None,
                        "row_number": row_number,
                        "filename": self.file_path.name,
                        "encoding": used_encoding,
                        "columns": norm_columns,
                        "record": cleaned_row,
                    },
                )
            )
            result.stats["rows_extracted"] += 1

        return result
