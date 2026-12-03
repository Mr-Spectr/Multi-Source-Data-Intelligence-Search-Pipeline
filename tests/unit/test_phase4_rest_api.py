"""Phase 4 tests: REST API connector auth, pagination, retries, rate limits, and errors."""

import json
import uuid

import httpx
import pytest

from app.connectors.api.rest_connector import RestApiConnector


def test_rest_api_bearer_auth_and_page_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_BEARER_TOKEN", "secret-token-123")
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )

    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("Authorization", ""))
        page = int(request.url.params.get("page", "1"))
        if page == 1:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "items": [
                            {"id": 1, "title": "First", "body": "Alpha content"},
                            {"id": 2, "title": "Second", "body": "Beta content"},
                        ]
                    }
                },
            )
        if page == 2:
            return httpx.Response(
                200,
                json={"data": {"items": [{"id": 3, "title": "Third", "body": "Gamma content"}]}},
            )
        return httpx.Response(200, json={"data": {"items": []}})

    connector = RestApiConnector(
        url="https://api.example.com/v1/posts",
        source_id=uuid.uuid4(),
        source_name="Example API",
        auth_type="bearer",
        auth_env_var="TEST_BEARER_TOKEN",
        items_path="data.items",
        content_field="body",
        pagination_type="page",
        page_size=2,
        max_pages=5,
        transport=httpx.MockTransport(handler),
    )
    result = connector.extract()

    assert not result.errors
    assert len(result.documents) == 3
    assert result.stats["api_records_retrieved"] == 3
    assert result.stats["pages_fetched"] == 2
    assert seen_auth == ["Bearer secret-token-123", "Bearer secret-token-123"]
    assert result.documents[0].title == "First"
    assert result.documents[0].content == "Alpha content"
    assert result.documents[0].raw_content is not None


def test_rest_api_key_auth_and_cursor_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_API_KEY", "key-xyz")
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-Custom-Key") == "key-xyz"
        cursor = request.url.params.get("cursor")
        if cursor is None:
            return httpx.Response(
                200,
                json={"results": [{"id": "a", "title": "Item A"}], "meta": {"next": "cur-2"}},
            )
        return httpx.Response(
            200,
            json={"results": [{"id": "b", "title": "Item B"}], "meta": {"next": None}},
        )

    connector = RestApiConnector(
        url="https://api.example.com/v1/feed",
        source_id=uuid.uuid4(),
        source_name="Cursor API",
        auth_type="api_key",
        auth_env_var="TEST_API_KEY",
        api_key_header="X-Custom-Key",
        items_path="results",
        pagination_type="cursor",
        next_cursor_path="meta.next",
        transport=httpx.MockTransport(handler),
    )
    result = connector.extract()
    assert len(result.documents) == 2
    assert [d.title for d in result.documents] == ["Item A", "Item B"]


def test_rest_api_rate_limit_retries_and_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )
    attempts = 0
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, text="Too Many Requests")
        if attempts == 2:
            return httpx.Response(503, text="Upstream busy")
        return httpx.Response(200, json=[{"id": 10, "title": "Recovered"}])

    connector = RestApiConnector(
        url="https://api.example.com/v1/retry",
        source_id=uuid.uuid4(),
        source_name="Retry API",
        max_retries=3,
        backoff_base_seconds=0.5,
        sleep_fn=delays.append,
        transport=httpx.MockTransport(handler),
    )
    result = connector.extract()
    assert not result.errors
    assert len(result.documents) == 1
    assert attempts == 3
    assert delays == [2.0, 1.0]


def test_rest_api_invalid_json_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.core.security.socket.getaddrinfo",
        lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )

    bad_json_connector = RestApiConnector(
        url="https://api.example.com/v1/badjson",
        source_id=uuid.uuid4(),
        source_name="Bad JSON",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="<html>not json</html>")),
    )
    bad_json_res = bad_json_connector.extract()
    assert not bad_json_res.documents
    assert bad_json_res.errors[0].error_type == "InvalidJSONError"

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    delays: list[float] = []
    timeout_connector = RestApiConnector(
        url="https://api.example.com/v1/timeout",
        source_id=uuid.uuid4(),
        source_name="Timeout API",
        max_retries=2,
        backoff_base_seconds=0.25,
        sleep_fn=delays.append,
        transport=httpx.MockTransport(timeout_handler),
    )
    timeout_res = timeout_connector.extract()
    assert not timeout_res.documents
    assert timeout_res.errors[0].error_type == "ReadTimeout"
    assert delays == [0.25, 0.5]
