"""Configurable REST API connector with auth, pagination, rate-limit handling, and retries."""

import json
import os
import time
from typing import Any, Callable, Literal
from urllib.parse import urlencode, urlparse, urlunparse
import uuid

import httpx

from app.connectors.base import (
    BaseConnector,
    ConnectorErrorRecord,
    ConnectorResult,
    StandardDocument,
    compute_content_hash,
)
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import URLValidationError, validate_external_url

logger = get_logger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def extract_by_path(payload: Any, dotted_path: str | None) -> Any:
    """Safely traverse a dotted path (e.g., 'data.items') in nested dicts."""
    if not dotted_path:
        return payload
    current = payload
    for part in dotted_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def _append_query_params(url: str, params: dict[str, Any]) -> str:
    if not params:
        return url
    parsed = urlparse(url)
    query_str = urlencode(params, doseq=True)
    combined = f"{parsed.query}&{query_str}" if parsed.query else query_str
    return urlunparse(parsed._replace(query=combined))


class RestApiConnector(BaseConnector):
    """Configurable REST API ingestion connector supporting auth, pagination, and retries."""

    source_type = "api"

    def __init__(
        self,
        *,
        url: str,
        source_id: uuid.UUID,
        source_name: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        auth_type: Literal["none", "bearer", "api_key"] = "none",
        auth_env_var: str | None = None,
        api_key_header: str = "X-API-Key",
        api_key_in: Literal["header", "query"] = "header",
        api_key_query_param: str = "api_key",
        items_path: str | None = None,
        title_field: str = "title",
        content_field: str | None = None,
        id_field: str = "id",
        pagination_type: Literal["none", "page", "offset", "cursor", "next_url"] = "none",
        page_param: str = "page",
        page_size_param: str = "per_page",
        page_size: int = 50,
        offset_param: str = "offset",
        limit_param: str = "limit",
        cursor_param: str = "cursor",
        next_cursor_path: str = "next_cursor",
        next_url_path: str = "next",
        max_pages: int = 10,
        timeout_seconds: int = 15,
        max_retries: int = 3,
        backoff_base_seconds: float = 0.5,
        allow_private_networks: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.url = url
        self.source_id = source_id
        self.source_name = source_name
        self.headers = dict(headers or {})
        self.params = dict(params or {})
        self.auth_type = auth_type
        self.auth_env_var = auth_env_var
        self.api_key_header = api_key_header
        self.api_key_in = api_key_in
        self.api_key_query_param = api_key_query_param
        self.items_path = items_path
        self.title_field = title_field
        self.content_field = content_field
        self.id_field = id_field
        self.pagination_type = pagination_type
        self.page_param = page_param
        self.page_size_param = page_size_param
        self.page_size = page_size
        self.offset_param = offset_param
        self.limit_param = limit_param
        self.cursor_param = cursor_param
        self.next_cursor_path = next_cursor_path
        self.next_url_path = next_url_path
        self.max_pages = max(1, max_pages)
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, max_retries)
        self.backoff_base_seconds = backoff_base_seconds
        self.allow_private_networks = allow_private_networks
        self.transport = transport
        self.sleep_fn = sleep_fn

    def _resolve_secret(self) -> str | None:
        if self.auth_env_var:
            val = os.environ.get(self.auth_env_var)
            if val:
                return val
        settings = get_settings()
        if self.auth_type == "bearer":
            return settings.external_api_bearer_token
        if self.auth_type == "api_key":
            return settings.external_api_key
        return None

    def _build_auth(self, request_headers: dict[str, str], request_params: dict[str, Any]) -> None:
        if self.auth_type == "none":
            return
        secret = self._resolve_secret()
        if not secret:
            raise ValueError(
                f"Authentication '{self.auth_type}' configured but no credential found in environment"
            )
        if self.auth_type == "bearer":
            request_headers["Authorization"] = f"Bearer {secret}"
        elif self.auth_type == "api_key":
            if self.api_key_in == "query":
                request_params[self.api_key_query_param] = secret
            else:
                request_headers[self.api_key_header] = secret

    def _request_with_retries(
        self,
        client: httpx.Client,
        url: str,
        headers: dict[str, str],
        params: dict[str, Any],
    ) -> httpx.Response:
        validated_url = validate_external_url(
            url, allow_private_networks=self.allow_private_networks
        )
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = client.get(validated_url, headers=headers, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    raise
                delay = self.backoff_base_seconds * (2**attempt)
                logger.warning(
                    "REST API request error, retrying",
                    extra={
                        "event": "api_retry",
                        "attempt": attempt + 1,
                        "delay_seconds": delay,
                        "error_details": str(exc),
                    },
                )
                self.sleep_fn(delay)
                continue

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                retry_after = response.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    delay = float(retry_after)
                else:
                    delay = self.backoff_base_seconds * (2**attempt)
                logger.warning(
                    "REST API returned retryable HTTP status",
                    extra={
                        "event": "api_status_retry",
                        "status_code": response.status_code,
                        "attempt": attempt + 1,
                        "delay_seconds": delay,
                    },
                )
                self.sleep_fn(delay)
                continue

            return response

        assert last_exc is not None
        raise last_exc

    def _record_to_document(self, record: Any, page_num: int, idx: int, request_url: str) -> StandardDocument:
        raw_json = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str)
        if isinstance(record, dict):
            title_val = record.get(self.title_field) or record.get("name") or record.get("subject")
            title = str(title_val) if title_val is not None else f"{self.source_name} #{idx + 1}"

            if self.content_field and self.content_field in record:
                content = str(record[self.content_field])
            else:
                parts = [
                    f"{k}: {v}"
                    for k, v in record.items()
                    if v is not None and k != self.id_field
                ]
                content = "\n".join(parts) if parts else raw_json

            rec_id = record.get(self.id_field)
            item_url = (
                _append_query_params(request_url, {self.id_field: rec_id})
                if rec_id is not None
                else f"{request_url}#page={page_num}&item={idx}"
            )
            metadata = {
                "author": record.get("author"),
                "published_date": record.get("published_at") or record.get("created_at") or record.get("date"),
                "page_number": page_num,
                "record_id": str(rec_id) if rec_id is not None else None,
                "raw_keys": list(record.keys()),
            }
        else:
            title = f"{self.source_name} #{idx + 1}"
            content = str(record)
            item_url = f"{request_url}#page={page_num}&item={idx}"
            metadata = {"author": None, "published_date": None, "page_number": page_num}

        return StandardDocument(
            source_id=self.source_id,
            source_type="api",
            source_name=self.source_name,
            source_url=item_url,
            title=title,
            content=content,
            raw_content=raw_json,
            content_type="api_record",
            content_hash=compute_content_hash(content),
            metadata=metadata,
        )

    def extract(self) -> ConnectorResult:
        result = ConnectorResult(stats={"api_records_retrieved": 0, "pages_fetched": 0})
        request_headers = {"Accept": "application/json", **self.headers}
        base_params = dict(self.params)

        try:
            self._build_auth(request_headers, base_params)
            next_url: str | None = validate_external_url(
                self.url, allow_private_networks=self.allow_private_networks
            )
        except (URLValidationError, ValueError) as exc:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    document_reference=self.url,
                )
            )
            return result

        client_kwargs: dict[str, Any] = {
            "timeout": self.timeout_seconds,
            "follow_redirects": False,
        }
        if self.transport is not None:
            client_kwargs["transport"] = self.transport

        cursor_value: str | None = None

        with httpx.Client(**client_kwargs) as client:
            for page_idx in range(self.max_pages):
                if not next_url:
                    break

                page_num = page_idx + 1
                page_params = dict(base_params)
                if self.pagination_type == "page":
                    page_params[self.page_param] = page_num
                    page_params[self.page_size_param] = self.page_size
                elif self.pagination_type == "offset":
                    page_params[self.offset_param] = page_idx * self.page_size
                    page_params[self.limit_param] = self.page_size
                elif self.pagination_type == "cursor" and cursor_value:
                    page_params[self.cursor_param] = cursor_value
                elif self.pagination_type == "next_url" and page_idx > 0:
                    # next_url already embeds its query parameters
                    page_params = {}

                try:
                    response = self._request_with_retries(
                        client, next_url, request_headers, page_params
                    )
                except Exception as exc:
                    result.errors.append(
                        ConnectorErrorRecord(
                            error_type=type(exc).__name__,
                            error_message=str(exc),
                            document_reference=next_url,
                        )
                    )
                    break

                if response.status_code >= 400:
                    result.errors.append(
                        ConnectorErrorRecord(
                            error_type="HTTPStatusError",
                            error_message=f"HTTP {response.status_code}: {response.text[:300]}",
                            document_reference=str(response.url),
                        )
                    )
                    break

                try:
                    payload = response.json()
                except ValueError as exc:
                    result.errors.append(
                        ConnectorErrorRecord(
                            error_type="InvalidJSONError",
                            error_message=f"Malformed JSON response: {exc}",
                            document_reference=str(response.url),
                        )
                    )
                    break

                result.stats["pages_fetched"] += 1
                extracted = extract_by_path(payload, self.items_path)
                if extracted is None:
                    records: list[Any] = []
                elif isinstance(extracted, list):
                    records = extracted
                else:
                    records = [extracted]

                for idx, rec in enumerate(records):
                    doc = self._record_to_document(rec, page_num, idx, next_url)
                    result.documents.append(doc)
                    result.stats["api_records_retrieved"] += 1

                # Determine next page continuation
                if self.pagination_type == "none":
                    break
                if self.pagination_type in {"page", "offset"}:
                    if len(records) < self.page_size:
                        break
                elif self.pagination_type == "cursor":
                    next_cursor = extract_by_path(payload, self.next_cursor_path)
                    if not next_cursor:
                        break
                    cursor_value = str(next_cursor)
                elif self.pagination_type == "next_url":
                    nxt = extract_by_path(payload, self.next_url_path)
                    if not nxt:
                        break
                    next_url = str(nxt)

        return result
