"""Google Drive folder connector, OFFLINE PREPARATION (plan M1, Drive linking and importing).

Pure mapping from Drive file metadata plus file bytes to ImportedItems. The Drive client is injected
(Protocol below). Nothing here does OAuth, holds a token or touches the network; no real client exists
yet. A real client needs a human OAuth consent and a plan-owned OAuth client, both still pending.

Rules (all tested with fixtures):
- A folder listing over max_files, an oversize file, or any client failure fails the WHOLE sync with a typed
  SourceError. Partial results are never returned, so a transient error cannot make stored items look
  deleted upstream.
- Folders, shortcuts, trashed files and unsupported mime types are skipped and reported by reason, not hidden.
- external_id is the Drive file id (stable across renames). The version marker (modifiedTime, md5) is kept in
  metadata only; change detection stays content-hash based like every other connector.
"""
from __future__ import annotations

import hashlib
import itertools
from dataclasses import dataclass
from typing import Protocol

from app.application.source_connectors.documents import import_docx
from app.application.source_connectors.encoding import decode_bytes
from app.domain.source_errors import SourceError
from app.domain.source_ingest import ImportedItem

CONNECTOR_KIND = "drive"
MAX_FILES = 200
MAX_FILE_BYTES = 10 * 1024 * 1024
GDOC = "application/vnd.google-apps.document"
FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT_MIMES = ("text/plain", "text/markdown")


class DriveClient(Protocol):
    def list_folder(self, folder_id: str) -> list[dict]: ...
    def read_file(self, file_id: str, mime_type: str) -> bytes:
        """Exported plain text for a Google Doc, raw bytes for other types."""


@dataclass(frozen=True)
class DriveImport:
    items: list[ImportedItem]
    skipped: list[dict]


def _short(v, limit: int = 64):
    """Metadata is stored later: keep only short plain strings, never nested or huge values."""
    return v if isinstance(v, str) and len(v) <= limit else None


def _skip_reason(f: dict) -> str | None:
    if f.get("trashed"):
        return "trashed"
    m = f.get("mimeType")
    if m == FOLDER:
        return "folder"
    if m == SHORTCUT:
        return "shortcut"
    if m != GDOC and m != DOCX and m not in TEXT_MIMES:
        return "unsupported_mime"
    return None


def import_drive_folder(client: DriveClient, folder_id: str, *, max_files: int = MAX_FILES) -> DriveImport:
    if not isinstance(folder_id, str) or not folder_id.strip():
        raise ValueError("folder_id is required")
    try:
        # bounded consumption: never materialise more than max_files + 1 entries, even from an endless iterator
        files = list(itertools.islice(iter(client.list_folder(folder_id.strip())), max_files + 1))
    except Exception:  # noqa: BLE001 - typed, secret-safe code only
        raise SourceError("FETCH_FAILED") from None
    if len(files) > max_files:
        raise SourceError("TOO_LARGE")
    items, skipped, seen = [], [], set()
    for f in files:
        fid = f.get("id") if isinstance(f, dict) else None
        if not isinstance(fid, str) or not fid.strip():
            raise SourceError("INVALID_ITEM")
        if fid in seen:
            raise SourceError("DUPLICATE_ID")
        seen.add(fid)
        why = _skip_reason(f)
        if why:
            skipped.append({"id": fid, "name": str(f.get("name", ""))[:200], "reason": why})
            continue
        size = f.get("size")
        if isinstance(size, (int, str)) and str(size).isdigit() and int(size) > MAX_FILE_BYTES:
            raise SourceError("TOO_LARGE")
        mime, name = f["mimeType"], str(f.get("name") or fid)[:300]
        try:
            data = client.read_file(fid, mime)
        except Exception:  # noqa: BLE001
            raise SourceError("FETCH_FAILED") from None
        if not isinstance(data, (bytes, bytearray)):
            raise SourceError("CONTENT_UNREADABLE")
        if len(data) > MAX_FILE_BYTES:
            raise SourceError("TOO_LARGE")
        if mime == DOCX:
            got = import_docx(fid, bytes(data), name)
            item = got[0]
        else:
            text = decode_bytes(bytes(data), "utf-8")
            if not text.strip():
                raise SourceError("CONTENT_EMPTY")
            item = ImportedItem(fid, name, text, hashlib.sha256(text.encode("utf-8")).hexdigest(),
                                "text/plain")
        meta = {"drive_file_id": fid[:200], "drive_mime": mime, "modified_time": _short(f.get("modifiedTime")), "md5": _short(f.get("md5Checksum"))}
        items.append(ImportedItem(item.external_id, item.title, item.content, item.content_sha256, item.mime_type,
                                  item.published_at, {**item.metadata, **meta}))
    return DriveImport(items, skipped)
