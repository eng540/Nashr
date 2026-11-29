"""Word (.docx) and EPUB connectors (phase 1). Input is bytes; no network."""
import hashlib
import io
import zipfile

from app.domain.source_ingest import ImportedItem


MAX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ENTRIES = 2000
MAX_RATIO = 200


def _header_precheck(infos) -> None:
    """Cheap early reject from declared sizes. NOT the security control: the stream
    count in check_zip_safe is. (zipfile itself truncates reads at the declared size,
    so a forged header cannot inflate output; it fails CRC instead.)"""
    if len(infos) > MAX_ENTRIES:
        raise ValueError("archive has too many entries")
    if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
        raise ValueError("archive uncompressed size exceeds cap")


def check_zip_safe(data: bytes) -> None:
    """Reject archive bombs. Header sizes are untrusted, so every member is
    actually decompressed in bounded chunks and the real byte count is capped."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("unreadable archive") from exc
    infos = z.infolist()
    _header_precheck(infos)
    total = 0
    try:
        for info in infos:
            if info.is_dir():
                continue
            with z.open(info) as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_UNCOMPRESSED:
                        raise ValueError("archive uncompressed size exceeds cap")
                    if total > MAX_RATIO * max(len(data), 1):
                        raise ValueError("archive compression ratio too high")
    except (zipfile.BadZipFile, EOFError, OSError, NotImplementedError) as exc:
        raise ValueError(f"unreadable archive: {exc}") from exc


def _item(ext_id, title, text, mime):
    if not text.strip():
        raise ValueError("document has no readable text")
    return ImportedItem(ext_id, title or ext_id, text,
                        hashlib.sha256(text.encode("utf-8")).hexdigest(), mime)


def import_docx(document_id: str, data: bytes, title: str = "") -> list[ImportedItem]:
    import docx
    check_zip_safe(data)
    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"unreadable docx: {exc}") from exc
    text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    return [_item(document_id, title, text, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]


def import_epub(book_id: str, data: bytes, title: str = "") -> list[ImportedItem]:
    """Each XHTML chapter becomes one item (id = book_id#path) so updates stay granular."""
    from app.application.source_connectors.webpage import _Text
    check_zip_safe(data)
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
