"""Scrapy spider for domain-restricted multi-page website crawling."""

from urllib.parse import urlparse, urlunparse
import uuid

import scrapy
from scrapy.http import Response

from app.connectors.web.beautifulsoup_scraper import extract_html_document
from app.connectors.web.scrapy_crawler.items import WebPageItem


def normalize_crawl_url(url: str) -> str:
    """Normalize URL for consistent visited-set deduplication."""
    parsed = urlparse(url.strip())
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            parsed.query,
            "",
        )
    )


class WebsiteCrawlSpider(scrapy.Spider):
    """Crawl internal links within an allowed domain with depth and page limits."""

    name = "website_crawl"

    def __init__(
        self,
        start_url: str,
        source_id: str,
        source_name: str,
        allowed_domain: str | None = None,
        max_pages: int = 25,
        max_depth: int = 2,
        allow_private_networks: bool = False,
        *args,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.start_urls = [start_url]
        parsed = urlparse(start_url)
        domain = allowed_domain or parsed.hostname or ""
        self.allowed_domains = [domain] if domain else []
        self.source_id = str(uuid.UUID(str(source_id)))
        self.source_name = source_name
        self.max_pages = max(1, int(max_pages))
        self.max_depth = max(0, int(max_depth))
        self.allow_private_networks = bool(allow_private_networks)

        self.visited_urls: set[str] = set()
        self.parsed_urls: set[str] = set()
        self.discovered_urls: set[str] = {normalize_crawl_url(start_url)}
        self.pages_scraped: int = 0
        self.collected_items: list[dict] = []
        self.crawl_errors: list[dict] = []

    async def start(self):
        for url in self.start_urls:
            norm = normalize_crawl_url(url)
            self.visited_urls.add(norm)
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                errback=self.handle_error,
                meta={"crawl_depth": 0},
                dont_filter=False,
            )

    def handle_error(self, failure) -> None:
        request_url = getattr(failure.request, "url", None)
        self.crawl_errors.append(
            {
                "error_type": failure.type.__name__ if failure.type else "CrawlError",
                "error_message": str(failure.value),
                "document_reference": request_url,
            }
        )

    def parse(self, response: Response):
        if response.status >= 400:
            self.crawl_errors.append(
                {
                    "error_type": "HTTPStatusError",
                    "error_message": f"HTTP {response.status} on {response.url}",
                    "document_reference": response.url,
                }
            )
            return

        if self.pages_scraped >= self.max_pages:
            return

        content_type_header = response.headers.get("Content-Type", b"").decode("latin1").lower()
        if content_type_header and "html" not in content_type_header and "xml" not in content_type_header:
            return

        norm_current = normalize_crawl_url(response.url)
        if norm_current in self.parsed_urls:
            return
        self.parsed_urls.add(norm_current)

        self.pages_scraped += 1
        current_depth = int(response.meta.get("crawl_depth", response.meta.get("depth", 0)))

        doc, internal_links = extract_html_document(
            html=response.text,
            url=response.url,
            source_id=uuid.UUID(self.source_id),
            source_name=self.source_name,
            status_code=response.status,
        )

        yield WebPageItem(
            source_id=str(doc.source_id),
            source_name=doc.source_name,
            source_url=doc.source_url,
            title=doc.title,
            content=doc.content,
            raw_content=doc.raw_content,
            content_type=doc.content_type,
            content_hash=doc.content_hash,
            metadata={**doc.metadata, "crawl_depth": current_depth},
        )

        if current_depth >= self.max_depth or self.pages_scraped >= self.max_pages:
            return

        base_host = (urlparse(response.url).hostname or "").lower()
        for link in internal_links:
            link_host = (urlparse(link).hostname or "").lower()
            if self.allowed_domains and link_host not in [d.lower() for d in self.allowed_domains]:
                continue
            if base_host and link_host != base_host:
                continue

            norm_link = normalize_crawl_url(link)
            self.discovered_urls.add(norm_link)
            if norm_link in self.visited_urls:
                continue

            self.visited_urls.add(norm_link)
            yield response.follow(
                link,
                callback=self.parse,
                errback=self.handle_error,
                meta={"crawl_depth": current_depth + 1},
            )
