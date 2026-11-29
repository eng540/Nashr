"""Web page connector (phase 1). Fetching is injected; this parses HTML to text."""
import hashlib
from html.parser import HTMLParser

from app.domain.source_errors import SourceError
from app.domain.source_ingest import ImportedItem

CONNECTOR_KIND = "web"
_SKIP = {"script", "style", "noscript", "template"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.title, self._skip, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip()
        elif not self._skip and data.strip():
            self.parts.append(data.strip())


def import_page(url: str, html: str) -> list[ImportedItem]:
    """One page becomes one item keyed by its URL, with the URL kept as reference."""
    if not url.lower().startswith(("http://", "https://")):
        raise SourceError("URL_NOT_ALLOWED")
    p = _Text()
    p.feed(html)
    text = "\n".join(p.parts)
    if not text:
        raise SourceError("CONTENT_EMPTY")
    return [ImportedItem(url, p.title or url, text,
            hashlib.sha256(text.encode("utf-8")).hexdigest(), "text/html",
            metadata={"url": url})]
