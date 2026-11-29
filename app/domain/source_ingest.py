"""Scalable source-ingestion framework (execution plan phase 1).

Pure domain logic: connector registrations, per-source sync status, and the
idempotent classification of fetched items. No I/O, no database, no network.

Design rules from the approved plan:
- Connector kinds and knowledge-unit kinds are open strings, never closed
  enums, so new source types (drive, audio, video, books...) and new unit
  types (problems, solutions, cases...) are added without a rebuild.
- Deletion policy is declared, never destructive by default: an item that
  disappears upstream is flagged MISSING, not deleted.
- Sync failures schedule a bounded retry; the state is always visible.
"""
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


class SyncStatus(str, Enum):
    """Visible lifecycle of one registered source's last sync."""
    NEVER_RUN = "NEVER_RUN"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class ItemDisposition(str, Enum):
    """How one fetched item compares with what is already stored."""
    NEW = "NEW"
    UPDATED = "UPDATED"
    UNCHANGED = "UNCHANGED"
    MISSING = "MISSING"


@dataclass(frozen=True)
class ImportedItem:
    """One unit of content a connector fetched, before storage."""
    external_id: str
    title: str
    content: str
    content_sha256: str
    mime_type: str = "text/plain"
    published_at: datetime | None = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SourceRegistration:
    """One registered source with its visible sync state."""
    id: UUID
    connector_kind: str
    locator: str
    display_name: str
    created_at: datetime
    active: bool = True
    last_sync_at: datetime | None = None
    last_sync_status: SyncStatus = SyncStatus.NEVER_RUN
    last_error: str | None = None
    last_item_count: int = 0
    consecutive_failures: int = 0

    @classmethod
    def register(cls, connector_kind: str, locator: str, display_name: str) -> "SourceRegistration":
        if not connector_kind or not connector_kind.strip():
            raise ValueError("connector_kind is required")
        if not locator or not locator.strip():
            raise ValueError("locator is required")
        return cls(uuid4(), connector_kind.strip(), locator.strip(), display_name.strip(),
                   datetime.now(timezone.utc))

    def sync_succeeded(self, now: datetime, item_count: int) -> "SourceRegistration":
        return replace(self, last_sync_at=now, last_sync_status=SyncStatus.SUCCESS,
                       last_error=None, last_item_count=item_count, consecutive_failures=0)

    def sync_failed(self, now: datetime, error: str) -> "SourceRegistration":
        return replace(self, last_sync_at=now, last_sync_status=SyncStatus.FAILED,
                       last_error=error[:500], consecutive_failures=self.consecutive_failures + 1)

    def retry_due(self, max_retries: int = 3) -> bool:
        """A transient failure is retried automatically, bounded by max_retries."""
        return self.last_sync_status is SyncStatus.FAILED and self.active \
            and self.consecutive_failures < max_retries


@dataclass(frozen=True)
class ClassifiedItem:
    item: ImportedItem
    disposition: ItemDisposition


@dataclass(frozen=True)
class SyncClassification:
    """The full result of comparing one fetch with stored state."""
    classified: tuple[ClassifiedItem, ...]

    def by(self, disposition: ItemDisposition) -> tuple[ClassifiedItem, ...]:
        return tuple(c for c in self.classified if c.disposition is disposition)

    @property
    def stored_count(self) -> int:
        return len([c for c in self.classified
                    if c.disposition in (ItemDisposition.NEW, ItemDisposition.UPDATED,
                                         ItemDisposition.UNCHANGED)])


def classify_fetch(fetched: list[ImportedItem],
                   stored_hashes: dict[str, str]) -> SyncClassification:
    """Classify a fetch against stored external_id -> content_sha256.

    Idempotence: re-fetching identical content yields only UNCHANGED rows, so
    re-import never duplicates. Updated content is UPDATED (the bank reflects
    the upstream change). A stored id absent from the fetch is MISSING:
    flagged and retained per the declared non-destructive deletion policy.
    Duplicate external_ids inside one fetch are rejected, not silently merged.
    """
    seen: set[str] = set()
    classified: list[ClassifiedItem] = []
    for item in fetched:
        if not item.external_id or not item.external_id.strip():
            raise ValueError("every imported item needs a stable external_id")
        if item.external_id in seen:
            raise ValueError(f"duplicate external_id in one fetch: {item.external_id}")
        seen.add(item.external_id)
        stored = stored_hashes.get(item.external_id)
        if stored is None:
            classified.append(ClassifiedItem(item, ItemDisposition.NEW))
        elif stored != item.content_sha256:
            classified.append(ClassifiedItem(item, ItemDisposition.UPDATED))
        else:
            classified.append(ClassifiedItem(item, ItemDisposition.UNCHANGED))
    for missing_id in sorted(set(stored_hashes) - seen):
        classified.append(ClassifiedItem(
            ImportedItem(missing_id, "", "", stored_hashes[missing_id]),
            ItemDisposition.MISSING))
    return SyncClassification(tuple(classified))
