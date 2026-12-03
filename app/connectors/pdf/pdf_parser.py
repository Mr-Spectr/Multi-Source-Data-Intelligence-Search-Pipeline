"""PDF parser using PyMuPDF (fitz) with page-level extraction and metadata."""

from pathlib import Path
from typing import Any
import uuid

import pymupdf

from app.connectors.base import (
    BaseConnector,
    ConnectorErrorRecord,
    ConnectorResult,
    StandardDocument,
    compute_content_hash,
)
from app.core.logging import get_logger

logger = get_logger(__name__)


class PDFParserConnector(BaseConnector):
    """Extract page-level StandardDocuments and metadata from PDF files."""

    source_type = "pdf"

    def __init__(
        self,
        *,
        file_path: str | Path,
        source_id: uuid.UUID,
        source_name: str,
        title_override: str | None = None,
    ) -> None:
        self.file_path = Path(file_path)
        self.source_id = source_id
        self.source_name = source_name
        self.title_override = title_override

    def extract(self) -> ConnectorResult:
        result = ConnectorResult(
            stats={
                "files_processed": 0,
                "total_pages": 0,
                "empty_pages": 0,
                "extracted_pages": 0,
            }
        )
        if not self.file_path.exists():
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="FileNotFoundError",
                    error_message=f"PDF file not found: {self.file_path}",
                    document_reference=str(self.file_path),
                )
            )
            return result

        try:
            doc = pymupdf.open(self.file_path)
        except Exception as exc:
            logger.warning(
                "Failed to open PDF file",
                extra={"event": "pdf_open_failed", "error_details": str(exc)},
            )
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="MalformedPDFError",
                    error_message=f"Unable to parse PDF '{self.file_path.name}': {exc}",
                    document_reference=self.file_path.name,
                )
            )
            return result

        try:
            raw_meta: dict[str, Any] = dict(doc.metadata or {})
            total_pages = len(doc)
            result.stats["files_processed"] = 1
            result.stats["total_pages"] = total_pages

            if total_pages == 0:
                result.errors.append(
                    ConnectorErrorRecord(
                        error_type="EmptyPDFError",
                        error_message=f"PDF '{self.file_path.name}' contains 0 pages",
                        document_reference=self.file_path.name,
                    )
                )
                return result

            doc_title = (
                self.title_override
                or (raw_meta.get("title") or "").strip()
                or self.file_path.stem
            )
            author = (raw_meta.get("author") or "").strip() or None
            published_date = (raw_meta.get("creationDate") or "").strip() or None

            for page_index in range(total_pages):
                page_number = page_index + 1
                try:
                    page = doc.load_page(page_index)
                    raw_text = page.get_text("text") or ""
                except Exception as exc:
                    result.errors.append(
                        ConnectorErrorRecord(
                            error_type="PageExtractionError",
                            error_message=f"Failed extracting page {page_number}: {exc}",
                            document_reference=f"{self.file_path.name}#page={page_number}",
                        )
                    )
                    continue

                cleaned_text = "\n".join(
                    line.strip() for line in raw_text.splitlines() if line.strip()
                ).strip()

                if not cleaned_text:
                    result.stats["empty_pages"] += 1
                    continue

                result.stats["extracted_pages"] += 1
                page_title = f"{doc_title} (Page {page_number})"
                result.documents.append(
                    StandardDocument(
                        source_id=self.source_id,
                        source_type="pdf",
                        source_name=self.source_name,
                        source_url=f"file://{self.file_path.name}#page={page_number}",
                        title=page_title,
                        content=cleaned_text,
                        raw_content=raw_text,
                        content_type="pdf_page",
                        content_hash=compute_content_hash(cleaned_text),
                        metadata={
                            "author": author,
                            "published_date": published_date,
                            "page_number": page_number,
                            "total_pages": total_pages,
                            "filename": self.file_path.name,
                            "subject": raw_meta.get("subject") or None,
                            "creator": raw_meta.get("creator") or None,
                        },
                    )
                )

            if result.stats["extracted_pages"] == 0 and not result.errors:
                result.errors.append(
                    ConnectorErrorRecord(
                        error_type="EmptyPDFError",
                        error_message=f"PDF '{self.file_path.name}' contains no extractable text",
                        document_reference=self.file_path.name,
                    )
                )
        finally:
            doc.close()

        return result
