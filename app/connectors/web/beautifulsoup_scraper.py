"""Single-page HTML scraper using Requests and BeautifulSoup."""

from typing import Any
from urllib.parse import urljoin, urlparse
import uuid

from bs4 import BeautifulSoup
import requests

from app.connectors.base import (
    BaseConnector,
    ConnectorErrorRecord,
    ConnectorResult,
    StandardDocument,
    compute_content_hash,
)
from app.core.logging import get_logger
from app.core.security import URLValidationError, validate_external_url

logger = get_logger(__name__)

_DEFAULT_USER_AGENT = "MultiSourceDataIntelligenceBot/0.1 (+https://example.org/bot)"


def _clean_text(text: str) -> str:
    """Collapse excessive whitespace while preserving readable separation."""
    return " ".join(text.split()).strip()


def extract_html_document(
    *,
    html: str,
    url: str,
    source_id: uuid.UUID,
    source_name: str,
    status_code: int | None = None,
) -> tuple[StandardDocument, list[str]]:
    """Parse HTML into a StandardDocument and return discovered internal/external links."""
    soup = BeautifulSoup(html, "lxml")

    # Strip non-content elements before extracting text
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    title_text: str | None = None
    if soup.title and soup.title.string:
        title_text = _clean_text(soup.title.string)
    if not title_text:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            title_text = _clean_text(str(og_title["content"]))

    headings: list[str] = []
    for level in ("h1", "h2", "h3", "h4", "h5", "h6"):
        for h in soup.find_all(level):
            txt = _clean_text(h.get_text(" ", strip=True))
            if txt:
                headings.append(txt)

    paragraphs: list[str] = []
    for p in soup.find_all("p"):
        txt = _clean_text(p.get_text(" ", strip=True))
        if txt:
            paragraphs.append(txt)

    # Fallback to body text if page has no <p> tags
    if not paragraphs:
        body = soup.body or soup
        body_txt = _clean_text(body.get_text(" ", strip=True))
        if body_txt:
            paragraphs.append(body_txt)

    # Collect links
    parsed_base = urlparse(url)
    links: list[str] = []
    seen_links: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        abs_url = urljoin(url, href)
        parsed_link = urlparse(abs_url)
        if parsed_link.scheme in {"http", "https"}:
            clean_link = parsed_link._replace(fragment="").geturl()
            if clean_link not in seen_links:
                seen_links.add(clean_link)
                links.append(clean_link)

    internal_links = [
        lnk for lnk in links if urlparse(lnk).netloc.lower() == parsed_base.netloc.lower()
    ]

    # Extract standard metadata tags
    author = None
    published_date = None
    description = None

    author_meta = soup.find("meta", attrs={"name": "author"})
    if author_meta and author_meta.get("content"):
        author = _clean_text(str(author_meta["content"]))

    for attr_name, attr_val in (
        ("property", "article:published_time"),
        ("name", "published_date"),
        ("name", "date"),
        ("name", "pubdate"),
    ):
        date_meta = soup.find("meta", attrs={attr_name: attr_val})
        if date_meta and date_meta.get("content"):
            published_date = _clean_text(str(date_meta["content"]))
            break

    desc_meta = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    if desc_meta and desc_meta.get("content"):
        description = _clean_text(str(desc_meta["content"]))

    canonical_tag = soup.find("link", attrs={"rel": "canonical"})
    canonical_url = (
        urljoin(url, str(canonical_tag["href"]))
        if canonical_tag and canonical_tag.get("href")
        else None
    )

    lang = soup.html.get("lang") if soup.html else None

    content_parts: list[str] = []
    if headings:
        content_parts.append("\n".join(headings))
    if paragraphs:
        content_parts.append("\n".join(paragraphs))
    content = "\n\n".join(content_parts).strip() or (title_text or "")

    metadata: dict[str, Any] = {
        "author": author,
        "published_date": published_date,
        "page_number": None,
        "description": description,
        "language": lang,
        "canonical_url": canonical_url,
        "headings": headings,
        "links_count": len(links),
        "internal_links": internal_links[:100],
        "status_code": status_code,
    }

    doc = StandardDocument(
        source_id=source_id,
        source_type="website",
        source_name=source_name,
        source_url=url,
        title=title_text,
        content=content,
        raw_content=html,
        content_type="article",
        content_hash=compute_content_hash(content),
        metadata=metadata,
    )
    return doc, internal_links


class SinglePageScraper(BaseConnector):
    """Scrape a single webpage safely with URL/redirect SSRF validation."""

    source_type = "website"

    def __init__(
        self,
        *,
        url: str,
        source_id: uuid.UUID,
        source_name: str,
        timeout_seconds: int = 15,
        max_redirects: int = 5,
        allow_private_networks: bool = False,
        headers: dict[str, str] | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.url = url
        self.source_id = source_id
        self.source_name = source_name
        self.timeout_seconds = timeout_seconds
        self.max_redirects = max_redirects
        self.allow_private_networks = allow_private_networks
        self.headers = {"User-Agent": _DEFAULT_USER_AGENT, **(headers or {})}
        self._session = session

    def _fetch_with_validated_redirects(self, start_url: str) -> requests.Response:
        current_url = validate_external_url(
            start_url,
            allow_private_networks=self.allow_private_networks,
        )
        sess = self._session or requests.Session()
        close_after = self._session is None
        try:
            for _ in range(self.max_redirects + 1):
                resp = sess.get(
                    current_url,
                    headers=self.headers,
                    timeout=self.timeout_seconds,
                    allow_redirects=False,
                )
                if 300 <= resp.status_code < 400 and resp.headers.get("Location"):
                    next_url = urljoin(current_url, resp.headers["Location"])
                    current_url = validate_external_url(
                        next_url,
                        allow_private_networks=self.allow_private_networks,
                    )
                    continue
                return resp
            raise requests.TooManyRedirects(
                f"Exceeded max_redirects ({self.max_redirects}) for {start_url}"
            )
        finally:
            if close_after:
                sess.close()

    def extract(self) -> ConnectorResult:
        result = ConnectorResult(stats={"pages_discovered": 1, "pages_scraped": 0})
        try:
            resp = self._fetch_with_validated_redirects(self.url)
        except URLValidationError as exc:
            logger.warning(
                "URL validation failed during single-page scrape",
                extra={"event": "scrape_url_invalid", "error_details": str(exc)},
            )
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="URLValidationError",
                    error_message=str(exc),
                    document_reference=self.url,
                )
            )
            return result
        except requests.RequestException as exc:
            logger.warning(
                "HTTP request failed during single-page scrape",
                extra={"event": "scrape_http_error", "error_details": str(exc)},
            )
            result.errors.append(
                ConnectorErrorRecord(
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    document_reference=self.url,
                )
            )
            return result

        if resp.status_code >= 400:
            result.errors.append(
                ConnectorErrorRecord(
                    error_type="HTTPStatusError",
                    error_message=f"HTTP {resp.status_code} returned for {resp.url or self.url}",
                    document_reference=resp.url or self.url,
                )
            )
            return result

        final_url = resp.url or self.url
        doc, internal_links = extract_html_document(
            html=resp.text,
            url=final_url,
            source_id=self.source_id,
            source_name=self.source_name,
            status_code=resp.status_code,
        )
        result.documents.append(doc)
        result.stats["pages_discovered"] = max(1, len(internal_links) + 1)
        result.stats["pages_scraped"] = 1
        return result
