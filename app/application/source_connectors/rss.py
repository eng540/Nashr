"""RSS/Atom connector (execution plan phase 1).

Parses feed bytes into ImportedItems with stable external_ids. Network fetch
lives outside this module; tests inject feed bytes directly.
"""
import hashlib
from datetime import datetime, timezone

from app.domain.source_errors import SourceError
from app.domain.source_ingest import ImportedItem

CONNECTOR_KIND = "rss"


def _entry_external_id(entry) -> str:
    for attr in ("id", "guid", "link"):
        value = getattr(entry, attr, None)
        if value:
            return str(value).strip()
    return hashlib.sha256(_entry_text(entry).encode("utf-8")).hexdigest()


def _entry_text(entry) -> str:
    content = getattr(entry, "content", None)
    if content and getattr(content[0], "value", None):
        return content[0].value
    return getattr(entry, "summary", None) or getattr(entry, "title", "") or ""


def _entry_published(entry) -> datetime | None:
    parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if parsed:
        return datetime(*parsed[:6], tzinfo=timezone.utc)
    return None


def parse_feed(feed_bytes: bytes, content_type: str | None = None) -> list[ImportedItem]:
    """Turn raw RSS/Atom bytes into ImportedItems; empty/broken feeds fail loudly."""
    import feedparser  # imported lazily so the domain stays dependency-free

    headers = {"content-type": content_type} if content_type else None
    parsed = feedparser.parse(feed_bytes, response_headers=headers)
    if parsed.bozo and not parsed.entries:
        raise SourceError("CONTENT_UNREADABLE")
    items = []
    for entry in parsed.entries:
        text = _entry_text(entry)
        items.append(ImportedItem(
            external_id=_entry_external_id(entry),
            title=getattr(entry, "title", "") or "(بدون عنوان)",
            content=text,
            content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            mime_type="text/html",
            published_at=_entry_published(entry),
            metadata={"link": getattr(entry, "link", None)},
        ))
    return items
