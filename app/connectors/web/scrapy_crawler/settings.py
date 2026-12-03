"""Default Scrapy crawler settings."""

BOT_NAME = "data_intelligence_crawler"

SPIDER_MODULES = ["app.connectors.web.scrapy_crawler.spiders"]
NEWSPIDER_MODULE = "app.connectors.web.scrapy_crawler.spiders"

ROBOTSTXT_OBEY = True
CONCURRENT_REQUESTS = 4
CONCURRENT_REQUESTS_PER_DOMAIN = 4
DOWNLOAD_DELAY = 0.25
DOWNLOAD_TIMEOUT = 15

DEPTH_LIMIT = 2
CLOSESPIDER_PAGECOUNT = 25

RETRY_ENABLED = True
RETRY_TIMES = 2
RETRY_HTTP_CODES = [500, 502, 503, 504, 429]

COOKIES_ENABLED = False
TELNETCONSOLE_ENABLED = False
HTTPCACHE_ENABLED = False
LOG_LEVEL = "WARNING"

USER_AGENT = "MultiSourceDataIntelligenceBot/0.1 (+https://example.org/bot)"

DOWNLOADER_MIDDLEWARES = {
    "app.connectors.web.scrapy_crawler.middlewares.SSRFProtectionMiddleware": 543,
}

ITEM_PIPELINES = {
    "app.connectors.web.scrapy_crawler.pipelines.StandardDocumentPipeline": 300,
}

REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"
