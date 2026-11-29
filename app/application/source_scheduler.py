"""Scheduled sync of registered URL sources (phase 1). Logic only: NOT wired into app startup.

Nothing here runs by itself. `run_due` is a bounded, sequential tick that a runner may call; the
runner is disabled unless NASHR_SOURCE_SCHEDULER=1 and no startup hook exists yet (enabling it in
production is a separate, user-gated change). There is no per-source interval column (adding one
needs a migration), so one global interval applies with failure backoff.
Only active rss/web registrations are synced. File sources sync by upload and are never fetched.
"""
import asyncio
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.application import source_fetch
from app.application.source_connectors import rss, webpage
from app.application.source_connectors.encoding import decode_bytes, sniff_declared
from app.application.source_sync_db import sync_registration
from app.infrastructure.database.models import SourceRegistrationModel

URL_KINDS = ("rss", "web")
DEFAULT_INTERVAL = timedelta(hours=6)
MIN_INTERVAL = timedelta(minutes=15)
MAX_BACKOFF = timedelta(hours=24)
MAX_PER_TICK = 5            # bounds outbound fetches per tick
_run_lock = asyncio.Lock()   # ticks never overlap within a process


def enabled() -> bool:
    return os.environ.get("NASHR_SOURCE_SCHEDULER") == "1"


def interval() -> timedelta:
    try:
        v = timedelta(minutes=int(os.environ.get("NASHR_SOURCE_SYNC_MINUTES", "")))
    except ValueError:
        return DEFAULT_INTERVAL
    return max(v, MIN_INTERVAL)   # never faster than 15 minutes


def next_due(row, base: timedelta) -> datetime | None:
    """None = never synced (due now). Failures double the wait, capped at MAX_BACKOFF."""
    if row.last_sync_at is None:
        return None
    last = row.last_sync_at if row.last_sync_at.tzinfo else row.last_sync_at.replace(tzinfo=timezone.utc)
    wait = min(base * (2 ** min(row.consecutive_failures or 0, 10)), MAX_BACKOFF)
    return last + max(wait, base)


def select_due(rows, now: datetime, base: timedelta, limit: int = MAX_PER_TICK) -> list:
    due = []
    for r in rows:
        if not r.active or r.connector_kind not in URL_KINDS:
            continue
        nd = next_due(r, base)
        if nd is None or nd <= now:
            due.append((nd or datetime.min.replace(tzinfo=timezone.utc), str(r.id), r))
    due.sort(key=lambda t: (t[0], t[1]))   # never-run first, then oldest due
    return [r for _, _, r in due[:limit]]


def fetch_url_items(row):
    data, ctype = source_fetch.fetch_document(row.locator)
    if row.connector_kind == "rss":
        return rss.parse_feed(data, ctype)
    return webpage.import_page(row.locator, decode_bytes(data, sniff_declared(data, ctype)))


async def run_due(session, *, now: datetime | None = None, fetch=fetch_url_items,
                  base: timedelta | None = None, limit: int = MAX_PER_TICK) -> dict:
    """One bounded tick. Returns counts only (no URLs or content). A failing source never stops the others."""
    if _run_lock.locked():
        return {"skipped": "tick already running"}
    async with _run_lock:
        now = now or datetime.now(timezone.utc)
        rows = (await session.execute(select(SourceRegistrationModel).where(
            SourceRegistrationModel.active.is_(True)))).scalars().all()
        picked = select_due(rows, now, base or interval(), min(limit, MAX_PER_TICK))
        ok = failed = 0
        for row in picked:
            rid = row.id
            try:
                items = await asyncio.to_thread(fetch, row)
                err = None
            except Exception as exc:  # recorded by sync_registration as a reason code
                items, err = None, exc

            def get():
                if err is not None:
                    raise err
                return items
            res = await sync_registration(session, row, get)
            failed += 1 if "error" in res else 0
            ok += 0 if "error" in res else 1
        return {"due_selected": len(picked), "succeeded": ok, "failed": failed, "active_scanned": len(rows)}
