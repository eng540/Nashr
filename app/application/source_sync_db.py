"""Persist one source sync (phase 1). Failures roll back and are recorded as a status."""
import hashlib
import logging
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.source_errors import SourceError, reason_code
from app.domain.source_ingest import ItemDisposition, classify_fetch
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel

logger = logging.getLogger(__name__)
MAX_ID_LEN = 500


_IN_FLIGHT: set = set()   # registrations being synced by THIS process (single-process guard only)


def try_acquire(rid) -> bool:
    """False if a sync of this registration is already running here. Not a cross-process lock."""
    if rid in _IN_FLIGHT:
        return False
    _IN_FLIGHT.add(rid)
    return True


def release(rid) -> None:
    _IN_FLIGHT.discard(rid)


def stable_external_id(ext: str) -> str:
    """Long identifiers are replaced by a hash (never truncated, so no clamp collisions)."""
    ext = ext.strip()
    if len(ext) <= MAX_ID_LEN:
        return ext
    return "sha256:" + hashlib.sha256(ext.encode("utf-8")).hexdigest()


def _diag(exc: Exception) -> str:
    """Reason code only. The exception type is logged server-side; text and URLs never are."""
    code = reason_code(exc)
    if code == "INTERNAL_ERROR":
        logger.warning("source sync failed: %s", type(exc).__name__)
    return code


def _is_db(exc: Exception) -> bool:
    from sqlalchemy.exc import SQLAlchemyError
    return isinstance(exc, SQLAlchemyError)


async def _record_failure(session: AsyncSession, rid, diag: str) -> None:
    await session.rollback()
    row = await session.get(SourceRegistrationModel, rid)
    row.last_sync_at = datetime.now(timezone.utc)
    row.last_sync_status = "FAILED"
    row.last_error = diag[:500]
    row.consecutive_failures = (row.consecutive_failures or 0) + 1
    await session.commit()


async def sync_registration(session: AsyncSession, row: SourceRegistrationModel, fetch) -> dict:
    """fetch() returns list[ImportedItem]. Never raises for upstream/DB failures:
    the transaction is rolled back and the failure is recorded (static text + type)."""
    rid = row.id
    try:
        fetched = [i.__class__(**{**i.__dict__, "external_id": stable_external_id(i.external_id)})
                   for i in fetch()]
        existing = (await session.execute(select(SourceItemModel).where(
            SourceItemModel.registration_id == rid))).scalars().all()
        by_ext = {i.external_id: i for i in existing}
        result = classify_fetch(fetched, {k: v.content_sha256 for k, v in by_ext.items()})
        now = datetime.now(timezone.utc)
        counts = {d.value: 0 for d in ItemDisposition}
        for c in result.classified:
            counts[c.disposition.value] += 1
            it, model = c.item, by_ext.get(c.item.external_id)
            if c.disposition is ItemDisposition.NEW:
                session.add(SourceItemModel(id=uuid4(), registration_id=rid, external_id=it.external_id,
                    title=it.title[:1000], content=it.content, content_sha256=it.content_sha256,
                    mime_type=it.mime_type, missing_upstream=False, updated_at=now))
            elif c.disposition is ItemDisposition.UPDATED:
                model.title, model.content = it.title[:1000], it.content
                model.content_sha256, model.mime_type = it.content_sha256, it.mime_type
                model.missing_upstream, model.updated_at = False, now
            elif c.disposition is ItemDisposition.UNCHANGED:
                if model.missing_upstream:  # reappeared upstream with identical content
                    model.missing_upstream = False
            elif c.disposition is ItemDisposition.MISSING and model is not None:
                model.missing_upstream = True
        row.last_sync_at, row.last_sync_status = now, "SUCCESS"
        row.last_error, row.consecutive_failures = None, 0
        row.last_item_count = result.stored_count
        await session.commit()
        return counts
    except Exception as exc:  # incl. unique violations from concurrent syncs
        code = _diag(exc) if isinstance(exc, SourceError) else "STORAGE_ERROR" if _is_db(exc) else _diag(exc)
        await _record_failure(session, rid, code)
        return {"error": code}
