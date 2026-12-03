"""Scrapy item pipeline for deduplication and standardized output collection."""

from itemadapter import ItemAdapter
from scrapy import Spider
from scrapy.exceptions import DropItem


class StandardDocumentPipeline:
    """Deduplicates scraped items by URL and content hash before persisting/exporting."""

    def open_spider(self, spider: Spider) -> None:
        self.seen_urls: set[str] = set()
        self.seen_hashes: set[str] = set()
        if not hasattr(spider, "collected_items"):
            spider.collected_items = []

    def process_item(self, item, spider: Spider):
        adapter = ItemAdapter(item)
        url = adapter.get("source_url")
        content_hash = adapter.get("content_hash")

        if url and url in self.seen_urls:
            raise DropItem(f"Duplicate URL skipped: {url}")
        if content_hash and content_hash in self.seen_hashes:
            raise DropItem(f"Duplicate content hash skipped for {url}")

        if url:
            self.seen_urls.add(url)
        if content_hash:
            self.seen_hashes.add(content_hash)

        spider.collected_items.append(dict(adapter))
        return item
