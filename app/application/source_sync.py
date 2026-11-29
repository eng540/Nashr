"""Sync service (phase 1): runs one connector fetch against a store.

Store is a small protocol so the same logic runs on in-memory fixtures now and
on the database later (persistence is gated on the user's migration approval).
"""
from datetime import datetime, timezone
from typing import Callable, Protocol

from app.domain.source_errors import reason_code
from app.domain.source_ingest import (
    ImportedItem, ItemDisposition, SourceRegistration, classify_fetch,
)


class ItemStore(Protocol):
    def hashes(self, source_id) -> dict[str, str]: ...
    def upsert(self, source_id, item: ImportedItem) -> None: ...
    def flag_missing(self, source_id, external_id: str) -> None: ...


class MemoryStore:
    def __init__(self):
        self.items: dict = {}
        self.missing: set = set()

    def hashes(self, source_id):
        return {k[1]: v.content_sha256 for k, v in self.items.items() if k[0] == source_id}

    def upsert(self, source_id, item):
        self.items[(source_id, item.external_id)] = item
        self.missing.discard((source_id, item.external_id))

    def flag_missing(self, source_id, external_id):
        self.missing.add((source_id, external_id))


def run_sync(reg: SourceRegistration, fetch: Callable[[], list[ImportedItem]],
             store: ItemStore, now: datetime | None = None) -> tuple[SourceRegistration, dict]:
    """One sync. Failures never touch stored items; the status records the error."""
    now = now or datetime.now(timezone.utc)
    try:
        fetched = fetch()
        result = classify_fetch(fetched, store.hashes(reg.id))
    except Exception as exc:  # connector or classification failure: visible, bounded retry
        diag = reason_code(exc)  # typed code only; never raw exception text or URLs
        return reg.sync_failed(now, diag), {"error": diag}
    counts = {d.value: 0 for d in ItemDisposition}
    for c in result.classified:
        counts[c.disposition.value] += 1
        if c.disposition in (ItemDisposition.NEW, ItemDisposition.UPDATED):
            store.upsert(reg.id, c.item)
        elif c.disposition is ItemDisposition.MISSING:
            store.flag_missing(reg.id, c.item.external_id)
    return reg.sync_succeeded(now, result.stored_count), counts
