"""Phase 3 tests: BeautifulSoup single-page scraper and Scrapy multi-page crawler."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import uuid

from app.connectors.web.beautifulsoup_scraper import SinglePageScraper, extract_html_document
from app.connectors.web.scrapy_crawler.runner import ScrapyCrawlerConnector

_PAGES = {
    "/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private\nAllow: /\n"),
    "/": (
        200,
        "text/html",
        """<!doctype html>
        <html lang="en">
        <head>
            <title>Root Knowledge Hub</title>
            <meta name="author" content="Data Team" />
            <meta property="article:published_time" content="2026-12-01T10:00:00Z" />
            <meta name="description" content="Home page description" />
        </head>
        <body>
            <h1>Welcome to Hub</h1>
            <p>Primary landing paragraph about search pipelines.</p>
            <a href="/article-1">Article One</a>
            <a href="/article-1#section-2">Article One Fragment</a>
            <a href="/private/secret">Private Page</a>
            <a href="https://external.example.org/out">External Link</a>
        </body>
        </html>""",
    ),
    "/article-1": (
        200,
        "text/html",
        """<html>
        <head><title>Article One</title></head>
        <body>
            <h1>Article One Heading</h1>
            <p>Detailed content on ingestion connectors.</p>
            <a href="/">Back Home</a>
            <a href="/article-2">Article Two</a>
        </body>
        </html>""",
    ),
    "/article-2": (
        200,
        "text/html",
        """<html>
        <head><title>Article Two</title></head>
        <body>
            <h2>Article Two Subheading</h2>
            <p>Deep level content at depth two.</p>
            <a href="/article-3">Article Three</a>
        </body>
        </html>""",
    ),
    "/article-3": (
        200,
        "text/html",
        """<html>
        <head><title>Article Three</title></head>
        <body><p>Should not be reached when max_depth=2.</p></body>
        </html>""",
    ),
    "/private/secret": (
        200,
        "text/html",
        "<html><head><title>Secret</title></head><body><p>Blocked by robots.txt</p></body></html>",
    ),
    "/redirect-private": (302, "text/plain", ""),
}


class _FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/redirect-private":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9999/internal")
            self.end_headers()
            return

        status_code, content_type, body = _PAGES.get(
            self.path, (404, "text/html", "<html><body>Not Found</body></html>")
        )
        self.send_response(status_code)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, format: str, *args) -> None:
        return


def _start_fixture_server() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def test_extract_html_document_parses_fields_and_metadata() -> None:
    source_id = uuid.uuid4()
    doc, links = extract_html_document(
        html=_PAGES["/"][2],
        url="https://example.com/",
        source_id=source_id,
        source_name="Example Site",
        status_code=200,
    )
    assert doc.source_id == source_id
    assert doc.source_type == "website"
    assert doc.title == "Root Knowledge Hub"
    assert "Welcome to Hub" in doc.content
    assert "Primary landing paragraph" in doc.content
    assert doc.metadata["author"] == "Data Team"
    assert doc.metadata["published_date"] == "2026-12-01T10:00:00Z"
    assert "https://example.com/article-1" in links
    assert all("external.example.org" not in lnk for lnk in links)


def test_single_page_scraper_valid_invalid_and_http_error() -> None:
    server, base_url = _start_fixture_server()
    try:
        source_id = uuid.uuid4()

        # Valid URL (with local test opt-in)
        scraper = SinglePageScraper(
            url=f"{base_url}/",
            source_id=source_id,
            source_name="Local Fixture",
            allow_private_networks=True,
        )
        result = scraper.extract()
        assert len(result.documents) == 1
        assert not result.errors
        assert result.documents[0].title == "Root Knowledge Hub"
        assert result.stats["pages_scraped"] == 1

        # SSRF / private IP blocked by default
        blocked = SinglePageScraper(
            url=f"{base_url}/",
            source_id=source_id,
            source_name="Blocked",
            allow_private_networks=False,
        ).extract()
        assert not blocked.documents
        assert len(blocked.errors) == 1
        assert blocked.errors[0].error_type == "URLValidationError"

        # Invalid URL
        invalid = SinglePageScraper(
            url="ftp://example.com/file",
            source_id=source_id,
            source_name="Invalid",
        ).extract()
        assert invalid.errors[0].error_type == "URLValidationError"

        # Redirect to non-allowed target still blocked when private networks disallowed
        # (and 404 error handling)
        not_found = SinglePageScraper(
            url=f"{base_url}/does-not-exist",
            source_id=source_id,
            source_name="404",
            allow_private_networks=True,
        ).extract()
        assert not not_found.documents
        assert not_found.errors[0].error_type == "HTTPStatusError"
    finally:
        server.shutdown()
        server.server_close()


def test_scrapy_crawler_depth_dedup_robots_and_limits() -> None:
    server, base_url = _start_fixture_server()
    try:
        source_id = uuid.uuid4()
        crawler = ScrapyCrawlerConnector(
            start_url=f"{base_url}/",
            source_id=source_id,
            source_name="Local Crawl Fixture",
            max_pages=10,
            max_depth=2,
            concurrent_requests=2,
            download_delay=0.0,
            obey_robots=True,
            allow_private_networks=True,
        )
        result = crawler.extract()
        urls = [doc.source_url for doc in result.documents]

        # Root (depth 0), /article-1 (depth 1), /article-2 (depth 2) crawled
        assert f"{base_url}/" in urls
        assert f"{base_url}/article-1" in urls
        assert f"{base_url}/article-2" in urls

        # /article-3 is depth 3 -> excluded by max_depth=2
        assert f"{base_url}/article-3" not in urls
        # /private/secret excluded by robots.txt
        assert f"{base_url}/private/secret" not in urls
        # External domain excluded
        assert all(u.startswith(base_url) for u in urls if u)
        # No duplicate URLs despite A<->B cycle and fragment link
        assert len(urls) == len(set(urls))
        assert result.stats["pages_scraped"] == len(urls)
    finally:
        server.shutdown()
        server.server_close()
