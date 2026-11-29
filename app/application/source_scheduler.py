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

from sqlalchemy import and_, or_, select

from app.application import source_fetch
from app.application.source_connectors import rss, webpage
from app.application.source_connectors.encoding import decode_bytes, sniff_declared
from app.application import source_sync_db
from app.application.source_sync_db import sync_registration
from app.infrastructure.database.models import SourceRegistrationModel

URL_KINDS = ("rss", "web")
DEFAULT_INTERVAL = timedelta(hours=6)
MIN_INTERVAL = timedelta(minutes=15)
MAX_BACKOFF = timedelta(hours=24)
MAX_PER_TICK = 5            # bounds outbound fetches per tick
_state = {"running": False}
_outstanding: set = set()    # fetch worker futures still running (a cancelled tick leaves them behind)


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


def due_condition(now: datetime, base: timedelta):
    """SQL form of next_due(): the exact due test per failure count, so rows that are not due (backoff)
    can never fill the page ahead of rows that are."""
    M = SourceRegistrationModel
    tiers = []
    for f in range(11):
        wait = max(min(base * (2 ** f), MAX_BACKOFF), base)
        cf = (M.consecutive_failures >= f) if f == 10 else (M.consecutive_failures == f)
        tiers.append(and_(cf, M.last_sync_at <= now - wait))
    return and_(M.active.is_(True), M.connector_kind.in_(URL_KINDS),
                or_(M.last_sync_at.is_(None), *tiers))


def fetch_url_items(row):
    data, ctype = source_fetch.fetch_document(row.locator)
    if row.connector_kind == "rss":
        return rss.parse_feed(data, ctype)
    return webpage.import_page(row.locator, decode_bytes(data, sniff_declared(data, ctype)))


async def run_due(session, *, now: datetime | None = None, fetch=fetch_url_items,
                  base: timedelta | None = None, limit: int = MAX_PER_TICK) -> dict:
    """One bounded tick. Returns counts only (no URLs or content). A failing source never stops the others.
    The DB query itself is bounded: due rows only (exact backoff test in SQL), never-run first, then
    oldest sync, LIMIT MAX_PER_TICK. A cancelled tick leaves its fetch worker running; until that worker
    finishes, its source stays busy and no new tick starts (same lesson as the candidate-scan admission)."""
    if _state["running"] or _outstanding:
        return {"skipped": "tick already running"}
    _state["running"] = True
    try:
        now = now or datetime.now(timezone.utc)
        n = min(limit, MAX_PER_TICK)
        M = SourceRegistrationModel
        rows = (await session.execute(select(M).where(due_condition(now, base or interval()))
                .order_by(M.last_sync_at.asc().nulls_first(), M.id).limit(n))).scalars().all()
        picked = select_due(rows, now, base or interval(), n)   # re-check in Python (defence in depth)
        ok = failed = busy = 0
        for row in picked:
            if not source_sync_db.try_acquire(row.id):   # an upload/manual sync of this source is running
                busy += 1
                continue
            res = await _one(session, row, fetch)   # _one owns releasing the source slot
            failed += 1 if "error" in res else 0
            ok += 0 if "error" in res else 1
        return {"due_selected": len(picked), "succeeded": ok, "failed": failed, "busy_skipped": busy}
    finally:
        _state["running"] = False


async def _one(session, row, fetch) -> dict:
    """Owns the source slot taken by the caller. Released when this call ends, EXCEPT if cancelled while the
    fetch thread still runs: then the worker's end releases it (never earlier, never leaked)."""
    rid = row.id
    handed_off = False
    try:
        fut = asyncio.ensure_future(asyncio.to_thread(fetch, row))
        _outstanding.add(fut)

        def done(f):
            _outstanding.discard(f)
            if not f.cancelled():
                f.exception()   # retrieved: an abandoned failure is never "never retrieved"
        fut.add_done_callback(done)
        try:
            items, err = await asyncio.shield(fut), None
        except asyncio.CancelledError:
            handed_off = True
            fut.add_done_callback(lambda f: source_sync_db.release(rid))   # slot held until the worker ends
            raise
        except Exception as exc:  # recorded by sync_registration as a reason code
            items, err = None, exc

        def get():
            if err is not None:
                raise err
            return items
        return await sync_registration(session, row, get)   # a cancel here leaves no worker: finally releases
    finally:
        if not handed_off:
            source_sync_db.release(rid)
