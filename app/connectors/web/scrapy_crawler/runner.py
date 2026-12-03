"""Runner executing WebsiteCrawlSpider in an isolated process and returning ConnectorResult."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

from scrapy.crawler import CrawlerProcess
from scrapy.settings import Settings as ScrapySettings

from app.connectors.base import (
    BaseConnector,
    ConnectorErrorRecord,
    ConnectorResult,
    StandardDocument,
)
from app.connectors.web.scrapy_crawler import settings as crawler_settings
from app.connectors.web.scrapy_crawler.spiders.website_spider import WebsiteCrawlSpider
from app.core.security import URLValidationError, validate_external_url


def run_spider_in_process(
    *,
    start_url: str,
    source_id: str,
    source_name: str,
    output_file: Path,
    allowed_domain: str | None = None,
    max_pages: int = 25,
    max_depth: int = 2,
    concurrent_requests: int = 4,
    download_delay: float = 0.25,
    obey_robots: bool = True,
    allow_private_networks: bool = False,
) -> dict:
    """Execute Scrapy CrawlerProcess (called inside subprocess CLI) and write output JSON."""
    settings = ScrapySettings()
    settings.setmodule(crawler_settings)
    settings.set("ROBOTSTXT_OBEY", obey_robots)
    settings.set("CONCURRENT_REQUESTS", max(1, concurrent_requests))
    settings.set("CONCURRENT_REQUESTS_PER_DOMAIN", max(1, concurrent_requests))
    settings.set("DOWNLOAD_DELAY", max(0.0, download_delay))
    settings.set("DEPTH_LIMIT", max(0, max_depth))
    settings.set("CLOSESPIDER_PAGECOUNT", max(1, max_pages))

    collected_payload: dict = {
        "items": [],
        "errors": [],
        "stats": {"pages_discovered": 0, "pages_scraped": 0},
    }

    process = CrawlerProcess(settings=settings)
    crawler = process.create_crawler(WebsiteCrawlSpider)

    def _on_spider_closed(spider: WebsiteCrawlSpider) -> None:
        collected_payload["items"] = spider.collected_items
        collected_payload["errors"] = spider.crawl_errors
        collected_payload["stats"] = {
            "pages_discovered": len(spider.discovered_urls),
            "pages_scraped": spider.pages_scraped,
        }

    from scrapy import signals

    crawler.signals.connect(_on_spider_closed, signal=signals.spider_closed)
    process.crawl(
        crawler,
        start_url=start_url,
        source_id=source_id,
        source_name=source_name,
        allowed_domain=allowed_domain,
        max_pages=max_pages,
        max_depth=max_depth,
        allow_private_networks=allow_private_networks,
    )
    process.start()

    output_file.write_text(json.dumps(collected_payload), encoding="utf-8")
    return collected_payload


class ScrapyCrawlerConnector(BaseConnector):
    """Multi-page Scrapy website crawler producing StandardDocuments."""

    source_type = "website"

    def __init__(
        self,
        *,
        start_url: str,
        source_id: uuid.UUID,
        source_name: str,
        allowed_domain: str | None = None,
        max_pages: int = 25,
        max_depth: int = 2,
        concurrent_requests: int = 4,
        download_delay: float = 0.1,
        obey_robots: bool = True,
        allow_private_networks: bool = False,
        timeout_seconds: int = 120,
    ) -> None:
        self.start_url = start_url
        self.source_id = source_id
        self.source_name = source_name
        self.allowed_domain = allowed_domain
        self.max_pages = max_pages
        self.max_depth = max_depth
        self.concurrent_requests = concurrent_requests
        self.download_delay = download_delay
        self.obey_robots = obey_robots
        self.allow_private_networks = allow_private_networks
        self.timeout_seconds = timeout_seconds

    def extract(self) -> ConnectorResult:
        result = ConnectorResult(stats={"pages_discovered": 0, "pages_scraped": 0})
        try:
            validated_url = validate_external_url(
                self.start_url,
                allow_private_networks=self.allow_private_networks,
            )
        except URLValidationError as exc:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="URLValidationError",
                    error_message=str(exc),
                    document_reference=self.start_url,
                )
            )
            return result

        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "crawl_output.json"
            cmd = [
                sys.executable,
                "-m",
                "app.connectors.web.scrapy_crawler.runner",
                "--start-url",
                validated_url,
                "--source-id",
                str(self.source_id),
                "--source-name",
                self.source_name,
                "--output-file",
                str(output_path),
                "--max-pages",
                str(self.max_pages),
                "--max-depth",
                str(self.max_depth),
                "--concurrent-requests",
                str(self.concurrent_requests),
                "--download-delay",
                str(self.download_delay),
            ]
            if self.allowed_domain:
                cmd.extend(["--allowed-domain", self.allowed_domain])
            if not self.obey_robots:
                cmd.append("--ignore-robots")
            if self.allow_private_networks:
                cmd.append("--allow-private-networks")

            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )

            if proc.returncode != 0 or not output_path.exists():
                result.errors.append(
                    ConnectorErrorRecord(
                        error_type="CrawlerExecutionError",
                        error_message=(proc.stderr or proc.stdout or "Scrapy process failed").strip(),
                        document_reference=validated_url,
                    )
                )
                return result

            payload = json.loads(output_path.read_text(encoding="utf-8"))

        for item in payload.get("items", []):
            result.documents.append(
                StandardDocument(
                    source_id=uuid.UUID(item["source_id"]),
                    source_type="website",
                    source_name=item["source_name"],
                    source_url=item.get("source_url"),
                    title=item.get("title"),
                    content=item["content"],
                    raw_content=item.get("raw_content"),
                    content_type=item.get("content_type", "article"),
                    content_hash=item.get("content_hash", ""),
                    metadata=item.get("metadata", {}),
                )
            )
        for err in payload.get("errors", []):
            result.errors.append(
                ConnectorErrorRecord(
                    error_type=err.get("error_type", "CrawlError"),
                    error_message=err.get("error_message", "Unknown crawl error"),
                    document_reference=err.get("document_reference"),
                )
            )
        result.stats.update(payload.get("stats", {}))
        return result


def _main() -> None:
    parser = argparse.ArgumentParser(description="Run WebsiteCrawlSpider in isolation.")
    parser.add_argument("--start-url", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--output-file", required=True)
    parser.add_argument("--allowed-domain", default=None)
    parser.add_argument("--max-pages", type=int, default=25)
    parser.add_argument("--max-depth", type=int, default=2)
    parser.add_argument("--concurrent-requests", type=int, default=4)
    parser.add_argument("--download-delay", type=float, default=0.1)
    parser.add_argument("--ignore-robots", action="store_true")
    parser.add_argument("--allow-private-networks", action="store_true")
    args = parser.parse_args()

    run_spider_in_process(
        start_url=args.start_url,
        source_id=args.source_id,
        source_name=args.source_name,
        output_file=Path(args.output_file),
        allowed_domain=args.allowed_domain,
        max_pages=args.max_pages,
        max_depth=args.max_depth,
        concurrent_requests=args.concurrent_requests,
        download_delay=args.download_delay,
        obey_robots=not args.ignore_robots,
        allow_private_networks=args.allow_private_networks,
    )


if __name__ == "__main__":
    _main()
