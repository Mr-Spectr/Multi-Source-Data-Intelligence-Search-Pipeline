"""Text cleaning utilities: HTML tag removal, control character stripping, whitespace normalization."""

import html
import re

from bs4 import BeautifulSoup

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_HTML_TAG_HINT_RE = re.compile(r"<[a-zA-Z!/][^>]*>")
_MULTI_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_BOILERPLATE_LINES_RE = re.compile(
    r"^(?:accept all cookies|cookie preferences|skip to main content|all rights reserved\.?)$",
    re.IGNORECASE,
)


class TextCleaner:
    """Clean extracted document text while preserving meaningful content."""

    def __init__(self, *, strip_boilerplate: bool = True) -> None:
        self.strip_boilerplate = strip_boilerplate

    def strip_html(self, text: str) -> str:
        """Remove HTML tags and unescape entities if HTML markup is present."""
        if not text:
            return ""
        decoded = html.unescape(text)
        if _HTML_TAG_HINT_RE.search(decoded):
            soup = BeautifulSoup(decoded, "lxml")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            return soup.get_text("\n", strip=False)
        return decoded

    def remove_control_characters(self, text: str) -> str:
        """Remove non-printable control characters while keeping tabs/newlines."""
        return _CONTROL_CHARS_RE.sub("", text)

    def normalize_whitespace(self, text: str) -> str:
        """Normalize horizontal spaces and collapse excessive blank lines."""
        lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in text.splitlines()]
        if self.strip_boilerplate:
            lines = [line for line in lines if not _BOILERPLATE_LINES_RE.match(line)]
        joined = "\n".join(lines)
        joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
        return joined.strip()

    def clean(self, text: str | None) -> str:
        """Apply full cleaning sequence safely."""
        if not text:
            return ""
        step1 = self.strip_html(text)
        step2 = self.remove_control_characters(step1)
        return self.normalize_whitespace(step2)
