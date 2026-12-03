"""Scrapy downloader middleware enforcing SSRF and URL validation."""

from scrapy import Request, Spider
from scrapy.exceptions import IgnoreRequest

from app.core.security import URLValidationError, validate_external_url


class SSRFProtectionMiddleware:
    """Validate outgoing Scrapy request URLs before downloading."""

    def process_request(self, request: Request, spider: Spider):
        allow_private = bool(getattr(spider, "allow_private_networks", False))
        try:
            validate_external_url(request.url, allow_private_networks=allow_private)
        except URLValidationError as exc:
            spider.logger.warning(f"Blocked unsafe URL {request.url}: {exc}")
            if hasattr(spider, "crawl_errors"):
                spider.crawl_errors.append(
                    {
                        "error_type": "URLValidationError",
                        "error_message": str(exc),
                        "document_reference": request.url,
                    }
                )
            raise IgnoreRequest(str(exc)) from exc
        return None
