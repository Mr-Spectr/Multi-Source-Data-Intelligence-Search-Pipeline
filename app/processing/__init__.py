"""Data processing pipeline package: cleaning, normalization, validation, deduplication."""

from app.processing.cleaner import TextCleaner
from app.processing.deduplicator import DocumentDeduplicator
from app.processing.normalizer import (
    DocumentNormalizer,
    extract_emails,
    normalize_date_string,
    normalize_field_name,
    normalize_url,
)
from app.processing.pipeline import DataProcessingPipeline, PipelineResult
from app.processing.validator import DocumentValidationError, DocumentValidator

__all__ = [
    "DataProcessingPipeline",
    "DocumentDeduplicator",
    "DocumentNormalizer",
    "DocumentValidationError",
    "DocumentValidator",
    "PipelineResult",
    "TextCleaner",
    "extract_emails",
    "normalize_date_string",
    "normalize_field_name",
    "normalize_url",
]
