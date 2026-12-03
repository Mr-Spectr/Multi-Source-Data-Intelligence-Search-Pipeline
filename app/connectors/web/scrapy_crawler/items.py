"""Scrapy Item definition for crawled webpages."""

import scrapy


class WebPageItem(scrapy.Item):
    """Structured item emitted by WebsiteCrawlSpider."""

    source_id = scrapy.Field()
    source_name = scrapy.Field()
    source_url = scrapy.Field()
    title = scrapy.Field()
    content = scrapy.Field()
    raw_content = scrapy.Field()
    content_type = scrapy.Field()
    content_hash = scrapy.Field()
    metadata = scrapy.Field()
