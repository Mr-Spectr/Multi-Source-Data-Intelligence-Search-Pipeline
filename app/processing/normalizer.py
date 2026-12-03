"""Normalization and Regex utilities for URLs, dates, field names, emails, and metadata."""

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from dateutil import parser as date_parser

from app.connectors.base import StandardDocument

_FIELD_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_ISO_DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_PDF_DATE_RE = re.compile(r"^D:(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?")


def normalize_field_name(name: str) -> str:
    """Normalize arbitrary field/key names into lowercase snake_case."""
    cleaned = _FIELD_NON_ALNUM_RE.sub("_", name.strip().lower()).strip("_")
    return cleaned or "field"


def normalize_url(url: str | None) -> str | None:
    """Normalize HTTP(S) or file:// URLs deterministically."""
    if not url or not isinstance(url, str):
        return None
    stripped = url.strip()
    if not stripped:
        return None
    parsed = urlparse(stripped)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https", "file"}:
        return stripped

    if scheme == "file":
        return stripped

    host = (parsed.hostname or "").lower()
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        netloc = host
    elif port:
        netloc = f"{host}:{port}"
    else:
        netloc = host

    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    sorted_query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)))
    return urlunparse((scheme, netloc, path, "", sorted_query, ""))


def normalize_date_string(value: Any) -> str | None:
    """Parse common date formats (including PDF D:YYYYMMDD...) into ISO-8601 strings."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None

    pdf_match = _PDF_DATE_RE.match(text)
    if pdf_match:
        y, m, d, hh, mm, ss = pdf_match.groups()
        hh = hh or "00"
        mm = mm or "00"
        ss = ss or "00"
        return f"{y}-{m}-{d}T{hh}:{mm}:{ss}Z"

    if _ISO_DATE_PREFIX_RE.match(text):
        try:
            dt = date_parser.isoparse(text)
            return dt.isoformat()
        except ValueError:
            pass

    try:
        dt = date_parser.parse(text)
        return dt.isoformat()
    except (ValueError, OverflowError):
        return text


def extract_emails(text: str) -> list[str]:
    """Extract unique email addresses from text in deterministic order."""
    if not text:
        return []
    seen: set[str] = set()
    emails: list[str] = []
    for match in _EMAIL_RE.findall(text):
        lowered = match.lower()
        if lowered not in seen:
            seen.add(lowered)
            emails.append(lowered)
    return emails


class DocumentNormalizer:
    """Normalize StandardDocument fields and metadata consistently."""

    def normalize_metadata(self, metadata: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(metadata, dict):
            return {"author": None, "published_date": None, "page_number": None}

        normalized: dict[str, Any] = {}
        for key, val in metadata.items():
            norm_key = normalize_field_name(str(key))
            if norm_key == "published_date":
                normalized[norm_key] = normalize_date_string(val)
            elif norm_key == "page_number" and val is not None:
                try:
                    normalized[norm_key] = int(val)
                except (TypeError, ValueError):
                    normalized[norm_key] = None
            elif isinstance(val, str):
                cleaned = " ".join(val.split()).strip()
                normalized[norm_key] = cleaned if cleaned else None
            else:
                normalized[norm_key] = val

        normalized.setdefault("author", None)
        normalized.setdefault("published_date", None)
        normalized.setdefault("page_number", None)
        return normalized

    def normalize(self, doc: StandardDocument) -> StandardDocument:
        norm_title = " ".join(doc.title.split()).strip() if doc.title else None
        norm_url = normalize_url(doc.source_url)
        norm_meta = self.normalize_metadata(doc.metadata)

        emails = extract_emails(doc.content)
        if emails and "extracted_emails" not in norm_meta:
            norm_meta["extracted_emails"] = emails

        return doc.model_copy(
            update={
                "source_url": norm_url,
                "title": norm_title,
                "content_type": normalize_field_name(doc.content_type),
                "metadata": norm_meta,
            }
        )
