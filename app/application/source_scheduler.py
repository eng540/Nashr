"""Scheduled sync of registered URL sources (phase 1). Logic only: NOT wired into app startup.

Nothing here runs by itself. `run_due` is a bounded, sequential tick that a runner may call; the
runner is disabled unless NASHR_SOURCE_SCHEDULER=1; the startup hook is wired in app/main.py lifespan (runner_lifespan, default off) (enabling it in
production is a separate, user-gated change). There is no per-source interval column (adding one
needs a migration), so one global interval applies with failure backoff.
Only active rss/web registrations are synced. File sources sync by upload and are never fetched.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_, select

from app.application import source_fetch
from app.application.source_connectors import rss, webpage
from app.application.source_connectors.encoding import decode_bytes, sniff_declared
from app.application import source_sync_db
from app.application.source_sync_db import sync_registration
from app.infrastructure.database.models import SourceRegistrationModel

logger = logging.getLogger(__name__)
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


MIN_PERIOD_S = 60.0
STOP_WAIT_S = 15.0


class SourceSyncRunner:
    """Background loop that calls run_due. NOT wired into the app: only constructed by `runner_lifespan`,
    which does nothing unless NASHR_SOURCE_SCHEDULER=1. Clock, sleep and fetch are injectable so tests
    control time and never touch the network. stop() cancels the loop, then waits up to STOP_WAIT_S for any
    fetch worker still running and reports what remains. A thread cannot be killed: if one outlives the wait,
    its source slot stays held until it really ends, and stop() says so (it never claims "nothing left")."""

    def __init__(self, session_factory, *, fetch=fetch_url_items, clock=None, sleep=asyncio.sleep,
                 period_s: float = 300.0, base: timedelta | None = None):
        self._factory, self._fetch, self._sleep = session_factory, fetch, sleep
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.period_s = max(float(period_s), MIN_PERIOD_S)
        self._base, self._task = base, None
        self.ticks = self.errors = 0

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            try:
                async with self._factory() as session:
                    await run_due(session, now=self._clock(), fetch=self._fetch, base=self._base)
                self.ticks += 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:   # class name only: a failing tick never kills the loop
                self.errors += 1
                logger.warning("source scheduler tick failed: %s", type(exc).__name__)
            await self._sleep(self.period_s)

    async def stop(self) -> dict:
        """Returns {"clean": bool, "workers_remaining": int}. clean=False means a fetch thread outlived
        STOP_WAIT_S: its source slot stays held (never released early) and the worker stays tracked until the
        thread really ends. Only counts are reported, no URLs or content."""
        t, self._task = self._task, None
        if t is not None:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                me = asyncio.current_task()
                if me is not None and me.cancelling():   # the caller of stop() was itself cancelled: honour it
                    raise
                # otherwise it is only our own loop task's cancellation, which we asked for
        if _outstanding:   # a cancelled tick leaves its fetch worker running: wait for it to end
            await asyncio.wait(set(_outstanding), timeout=STOP_WAIT_S)
        remaining = len(_outstanding)
        if remaining:
            logger.warning("source scheduler stop: %d fetch worker(s) still running after %.0fs", remaining, STOP_WAIT_S)
        return {"clean": remaining == 0, "workers_remaining": remaining}


@asynccontextmanager
async def runner_lifespan(session_factory, **kw):
    """Default OFF. With NASHR_SOURCE_SCHEDULER=1 it runs a SourceSyncRunner for the app's lifetime."""
    if not enabled():
        yield None
        return
    r = SourceSyncRunner(session_factory, **kw)
    await r.start()
    try:
        yield r
    finally:
        await r.stop()
