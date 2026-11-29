"""Word (.docx) and EPUB connectors (phase 1). Input is bytes; no network."""
import hashlib
import io
import zipfile

from app.domain.source_ingest import ImportedItem


def _item(ext_id, title, text, mime):
    if not text.strip():
        raise ValueError("document has no readable text")
    return ImportedItem(ext_id, title or ext_id, text,
                        hashlib.sha256(text.encode("utf-8")).hexdigest(), mime)


def import_docx(document_id: str, data: bytes, title: str = "") -> list[ImportedItem]:
    import docx
    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"unreadable docx: {exc}") from exc
    text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    return [_item(document_id, title, text, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]


def import_epub(book_id: str, data: bytes, title: str = "") -> list[ImportedItem]:
    """Each XHTML chapter becomes one item (id = book_id#path) so updates stay granular."""
    from app.application.source_connectors.webpage import _Text
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("unreadable epub") from exc
    items = []
    for name in sorted(z.namelist()):
        if name.lower().endswith((".xhtml", ".html", ".htm")):
            p = _Text()
            p.feed(z.read(name).decode("utf-8", "replace"))
            text = "\n".join(p.parts)
            if text.strip():
                items.append(_item(f"{book_id}#{name}", p.title or name, text, "application/xhtml+xml"))
    if not items:
        raise ValueError("epub has no readable chapters")
    return items
