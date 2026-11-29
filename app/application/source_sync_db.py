"""Persist one source sync (phase 1). Reuses the pure sync service."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.source_sync import MemoryStore, run_sync
from app.domain.source_ingest import ImportedItem, SourceRegistration, SyncStatus
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel


def to_domain(row: SourceRegistrationModel) -> SourceRegistration:
    return SourceRegistration(row.id, row.connector_kind, row.locator, row.display_name,
        row.created_at, row.active, row.last_sync_at, SyncStatus(row.last_sync_status),
        row.last_error, row.last_item_count, row.consecutive_failures)


async def sync_registration(session: AsyncSession, row: SourceRegistrationModel, fetch) -> dict:
    """fetch() returns list[ImportedItem]; failures are recorded, never raised."""
    existing = (await session.execute(select(SourceItemModel).where(
        SourceItemModel.registration_id == row.id))).scalars().all()
    by_ext = {i.external_id: i for i in existing}
    store = MemoryStore()
    for ext, it in by_ext.items():
        store.items[(row.id, ext)] = ImportedItem(ext, it.title, it.content, it.content_sha256, it.mime_type)
    before = dict(store.items)
    reg, counts = run_sync(to_domain(row), fetch, store, datetime.now(timezone.utc))
    now = datetime.now(timezone.utc)
    for key, item in store.items.items():
        if before.get(key) is item:
            continue
        model = by_ext.get(key[1])
        if model is None:
            session.add(SourceItemModel(id=uuid4(), registration_id=row.id, external_id=item.external_id,
                title=item.title[:1000], content=item.content, content_sha256=item.content_sha256,
                mime_type=item.mime_type, missing_upstream=False, updated_at=now))
        else:
            model.title, model.content = item.title[:1000], item.content
            model.content_sha256, model.mime_type = item.content_sha256, item.mime_type
            model.missing_upstream, model.updated_at = False, now
    for (_, ext) in store.missing:
        if ext in by_ext:
            by_ext[ext].missing_upstream = True
    row.last_sync_at, row.last_sync_status = reg.last_sync_at, reg.last_sync_status.value
    row.last_error, row.last_item_count = reg.last_error, reg.last_item_count
    row.consecutive_failures = reg.consecutive_failures
    await session.commit()
    return counts
