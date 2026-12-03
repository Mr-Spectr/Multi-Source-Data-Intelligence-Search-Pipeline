"""Website scraping and crawling connectors."""

from app.connectors.web.beautifulsoup_scraper import SinglePageScraper, extract_html_document
from app.connectors.web.scrapy_crawler.runner import ScrapyCrawlerConnector

__all__ = [
    "ScrapyCrawlerConnector",
    "SinglePageScraper",
    "extract_html_document",
]
