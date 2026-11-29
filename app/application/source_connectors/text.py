"""Plain-text / Markdown document connector (execution plan phase 1)."""
import hashlib

from app.domain.source_ingest import ImportedItem

CONNECTOR_KIND = "text"


def import_text(document_id: str, text: str, title: str = "") -> list[ImportedItem]:
    """One text document becomes one item, deduplicated by content hash."""
    if not document_id or not document_id.strip():
        raise ValueError("document_id is required")
    return [ImportedItem(
        external_id=document_id.strip(),
        title=title or document_id.strip(),
        content=text,
        content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        mime_type="text/plain",
    )]
