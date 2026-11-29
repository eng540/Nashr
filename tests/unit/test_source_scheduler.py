import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application import source_scheduler as sch
from app.domain.source_ingest import ImportedItem
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from tests.unit.test_source_model_constraints import _SyncAsAsync

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
BASE = timedelta(hours=1)


def _r(last=None, fails=0, kind="rss", active=True, rid=None):
    return NS(id=rid or uuid4(), last_sync_at=last, consecutive_failures=fails, connector_kind=kind, active=active)


def test_select_due_rules():
    never = _r(None, rid="b")
    old = _r(NOW - timedelta(hours=5), rid="c")
    fresh = _r(NOW - timedelta(minutes=10), rid="d")
    inactive = _r(None, active=False, rid="e")
    filesrc = _r(None, kind="text", rid="f")
    got = sch.select_due([fresh, old, inactive, filesrc, never], NOW, BASE)
    assert got == [never, old]                      # never-run first, then oldest due; others excluded


def test_backoff_doubles_and_is_capped():
    failing = _r(NOW - timedelta(hours=3), fails=2)  # waits 4h: not due at 3h
    assert sch.select_due([failing], NOW, BASE) == []
    assert sch.select_due([_r(NOW - timedelta(hours=4), fails=2)], NOW, BASE) != []
    capped = _r(NOW - timedelta(hours=23), fails=50)  # cap 24h
    assert sch.select_due([capped], NOW, BASE) == []
    assert sch.select_due([_r(NOW - timedelta(hours=24), fails=50)], NOW, BASE) != []


def test_naive_datetimes_from_sqlite_are_treated_as_utc():
    assert sch.select_due([_r((NOW - timedelta(hours=2)).replace(tzinfo=None))], NOW, BASE) != []


def test_limit_bound():
    rows = [_r(None, rid=f"{i:02d}") for i in range(20)]
    assert len(sch.select_due(rows, NOW, BASE)) == sch.MAX_PER_TICK
    assert len(sch.select_due(rows, NOW, BASE, limit=2)) == 2


def test_disabled_by_default_interval_floor_and_not_wired_into_startup(monkeypatch):
    monkeypatch.delenv("NASHR_SOURCE_SCHEDULER", raising=False)
    assert sch.enabled() is False
    monkeypatch.setenv("NASHR_SOURCE_SYNC_MINUTES", "1")
    assert sch.interval() == sch.MIN_INTERVAL
    monkeypatch.setenv("NASHR_SOURCE_SYNC_MINUTES", "junk")
    assert sch.interval() == sch.DEFAULT_INTERVAL
    import pathlib
    for p in pathlib.Path("app").rglob("*.py"):
        if p.name not in ("source_scheduler.py", "main.py"):
            assert "source_scheduler" not in p.read_text(), p   # only app/main.py wires it (default OFF, see test_runner_wiring)
    main = pathlib.Path("app/main.py").read_text()
    assert main.count("source_scheduler") == 1 and "from app.application.source_scheduler import runner_lifespan" in main


def _item(ext, text):
    return ImportedItem(external_id=ext, title="t", content=text,
                        content_sha256=hashlib.sha256(text.encode()).hexdigest())


def _db(tmp_path, specs):
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    SourceRegistrationModel.__table__.create(eng); SourceItemModel.__table__.create(eng)
    ids = {}
    with Session(eng) as s:
        for name, kind, active in specs:
            r = SourceRegistrationModel(id=uuid4(), connector_kind=kind, locator=f"https://e.org/{name}",
                                        display_name=name, active=active)
            s.add(r); ids[name] = r.id
        s.commit()
    return eng, ids


@pytest.mark.asyncio
async def test_run_due_isolates_failures_records_status_and_skips_not_due(tmp_path):
    eng, ids = _db(tmp_path, [("ok", "rss", True), ("bad", "rss", True), ("off", "rss", False), ("file", "text", True)])
    calls = []

    def fetch(row):
        calls.append(row.display_name)
        if row.display_name == "bad":
            raise RuntimeError("boom secret-url")
        return [_item("a", "hello world content one")]
    with Session(eng) as s:
        r1 = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=fetch, base=BASE)
        assert r1 == {"due_selected": 2, "succeeded": 1, "failed": 1, "busy_skipped": 0}
        assert sorted(calls) == ["bad", "ok"]                     # inactive and file sources never fetched
        ok, bad = s.get(SourceRegistrationModel, ids["ok"]), s.get(SourceRegistrationModel, ids["bad"])
        assert ok.last_sync_status == "SUCCESS" and ok.consecutive_failures == 0
        assert bad.last_sync_status == "FAILED" and bad.consecutive_failures == 1
        assert "secret-url" not in (bad.last_error or "")        # reason code only
        assert s.query(SourceItemModel).count() == 1
        calls.clear()
        later = datetime.now(timezone.utc)                         # just synced: nothing is due again
        r2 = await sch.run_due(_SyncAsAsync(s), now=later, fetch=fetch, base=timedelta(hours=1))
        assert r2["due_selected"] == 0 and calls == []


@pytest.mark.asyncio
async def test_overlapping_tick_is_skipped(tmp_path):
    eng, _ = _db(tmp_path, [("ok", "rss", True)])
    gate = asyncio.Event()

    def slow(row):
        import time
        time.sleep(0.2)
        return [_item("a", "hello world content one")]
    with Session(eng) as s:
        t = asyncio.create_task(sch.run_due(_SyncAsAsync(s), now=NOW, fetch=slow, base=BASE))
        await asyncio.sleep(0.05)
        assert await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=slow, base=BASE) == {"skipped": "tick already running"}
        assert (await t)["succeeded"] == 1
    gate.set()


@pytest.mark.asyncio
async def test_tick_cannot_exceed_max_per_tick_even_if_caller_asks_for_more(tmp_path):
    eng, _ = _db(tmp_path, [(f"s{i}", "rss", True) for i in range(8)])
    calls = []

    def fetch(row):
        calls.append(row.display_name)
        return [_item("a", "hello world content one")]
    with Session(eng) as s:
        r = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=fetch, base=BASE, limit=100)
    assert r["due_selected"] == sch.MAX_PER_TICK == len(calls)


@pytest.mark.asyncio
async def test_busy_source_returns_409_source_busy_from_routes_and_is_released(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from fastapi import FastAPI
    from app.api import source_registrations as api
    from app.application import source_sync_db
    from app.infrastructure.database.session import get_session
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    eng, ids = _db(tmp_path, [("f", "text", True), ("u", "rss", True)])
    s = Session(eng)

    class _WithRefresh(_SyncAsAsync):
        async def refresh(self, o): self.s.refresh(o)
    app = FastAPI(); app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: _WithRefresh(s)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        for rid, path in ((ids["f"], "upload"), (ids["u"], "sync")):
            assert source_sync_db.try_acquire(rid)            # another sync of this source is running
            kw = {"files": {"file": ("a.txt", b"hello world content")}} if path == "upload" else {}
            r = await ac.post(f"/api/source-registrations/{rid}/{path}", **kw)
            assert r.status_code == 409 and r.json()["detail"] == {"code": "SOURCE_BUSY"}, path
            assert s.get(SourceRegistrationModel, rid).last_sync_status == "NEVER_RUN"   # busy is not a failure
            source_sync_db.release(rid)
        r = await ac.post(f"/api/source-registrations/{ids['f']}/upload", files={"file": ("a.txt", "hello world content one".encode())})
        assert r.status_code == 200 and ids["f"] not in source_sync_db._IN_FLIGHT        # released after success
        monkeypatch.setattr(api.source_fetch, "fetch_document", lambda u: (_ for _ in ()).throw(RuntimeError("x")))
        r = await ac.post(f"/api/source-registrations/{ids['u']}/sync")
        assert r.status_code == 200 and ids["u"] not in source_sync_db._IN_FLIGHT         # released after failure
    s.close()


@pytest.mark.asyncio
async def test_scheduler_skips_busy_source_without_recording_failure(tmp_path):
    from app.application import source_sync_db
    eng, ids = _db(tmp_path, [("a", "rss", True), ("b", "rss", True)])
    calls = []

    def fetch(row):
        calls.append(row.display_name)
        return [_item("a", "hello world content one")]
    assert source_sync_db.try_acquire(ids["a"])
    try:
        with Session(eng) as s:
            r = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=fetch, base=BASE)
            assert r["busy_skipped"] == 1 and r["succeeded"] == 1 and calls == ["b"]
            assert s.get(SourceRegistrationModel, ids["a"]).last_sync_status == "NEVER_RUN"
    finally:
        source_sync_db.release(ids["a"])
    assert ids["b"] not in source_sync_db._IN_FLIGHT


@pytest.mark.asyncio
async def test_not_due_backoff_rows_cannot_starve_due_or_never_run_rows(tmp_path):
    eng, ids = _db(tmp_path, [(f"x{i}", "rss", True) for i in range(40)] + [("due_old", "rss", True), ("never", "rss", True)])
    with Session(eng) as s:
        for i in range(40):   # oldest syncs, but deep in backoff: NOT due
            r = s.get(SourceRegistrationModel, ids[f"x{i}"])
            r.last_sync_at = NOW - timedelta(hours=10 + i % 12); r.consecutive_failures = 8; r.last_sync_status = "FAILED"
        d = s.get(SourceRegistrationModel, ids["due_old"])
        d.last_sync_at = NOW - timedelta(hours=3); d.consecutive_failures = 1   # waits 2h: due
        s.commit()
    calls = []

    def fetch(row):
        calls.append(row.display_name)
        return [_item("a", "hello world content one")]
    with Session(eng) as s:
        r = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=fetch, base=BASE)
    assert r["due_selected"] == 2 and calls == ["never", "due_old"]


@pytest.mark.asyncio
async def test_cancel_mid_fetch_keeps_slot_and_tick_blocked_until_worker_finishes(tmp_path):
    import threading
    from app.application import source_sync_db
    eng, ids = _db(tmp_path, [("a", "rss", True)])
    started, release_w = threading.Event(), threading.Event()

    def blocking(row):
        started.set()
        release_w.wait(5)
        return [_item("a", "hello world content one")]
    with Session(eng) as s:
        t = asyncio.create_task(sch.run_due(_SyncAsAsync(s), now=NOW, fetch=blocking, base=BASE))
        while not started.is_set():
            await asyncio.sleep(0.01)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert ids["a"] in source_sync_db._IN_FLIGHT                    # not released early
        assert not source_sync_db.try_acquire(ids["a"])                 # manual sync still refused
        assert await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=blocking, base=BASE) == {"skipped": "tick already running"}
        release_w.set()
        for _ in range(100):
            if not sch._outstanding and ids["a"] not in source_sync_db._IN_FLIGHT:
                break
            await asyncio.sleep(0.02)
        assert not sch._outstanding and ids["a"] not in source_sync_db._IN_FLIGHT
        r = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=lambda row: [_item("a", "hello world content one")], base=BASE)
        assert r["succeeded"] == 1                                       # recovery


@pytest.mark.asyncio
async def test_selection_query_is_bounded_and_orders_never_run_first_on_postgres_too(tmp_path):
    from sqlalchemy.dialects import postgresql
    eng, _ = _db(tmp_path, [(f"s{i}", "rss", True) for i in range(30)])
    seen = []

    class Spy(_SyncAsAsync):
        async def execute(self, stmt):
            seen.append(stmt)
            return await super().execute(stmt)
    with Session(eng) as s:
        await sch.run_due(Spy(s), now=NOW, fetch=lambda row: [_item("a", "hello world content one")], base=BASE, limit=100)
    sel = [q for q in seen if "source_registrations" in str(q)][0]
    sql = str(sel.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert f"LIMIT {sch.MAX_PER_TICK}" in sql                 # the database never returns more than one tick
    assert "last_sync_at ASC NULLS FIRST" in sql              # never-run first (PG sorts NULLs last by default)


@pytest.mark.asyncio
async def test_route_cancel_during_fetch_keeps_source_busy_until_thread_ends(tmp_path, monkeypatch):
    import threading
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.api import source_registrations as api
    from app.application import source_sync_db
    from app.infrastructure.database.session import get_session
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    eng, ids = _db(tmp_path, [("u", "rss", True)])
    started, go = threading.Event(), threading.Event()

    def slow(url):
        started.set(); go.wait(5)
        return b"<rss><channel><item><guid>1</guid><title>t</title><description>hello world content</description></item></channel></rss>", "application/rss+xml"
    monkeypatch.setattr(api.source_fetch, "fetch_document", slow)
    s = Session(eng)

    class _R(_SyncAsAsync):
        async def refresh(self, o): self.s.refresh(o)
    app = FastAPI(); app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: _R(s)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        t = asyncio.create_task(ac.post(f"/api/source-registrations/{ids['u']}/sync"))
        while not started.is_set():
            await asyncio.sleep(0.01)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        await asyncio.sleep(0.05)
        assert ids["u"] in source_sync_db._IN_FLIGHT                     # slot held by the orphan thread
        r = await ac.post(f"/api/source-registrations/{ids['u']}/sync")
        assert r.status_code == 409 and r.json()["detail"] == {"code": "SOURCE_BUSY"}
        go.set()
        for _ in range(100):
            if ids["u"] not in source_sync_db._IN_FLIGHT:
                break
            await asyncio.sleep(0.02)
        assert ids["u"] not in source_sync_db._IN_FLIGHT                 # released only when the thread ended
    s.close()


class _StallSession(_SyncAsAsync):
    """Blocks forever on the first DB call (the sync/commit phase), after the fetch has finished."""
    def __init__(self, s):
        super().__init__(s); self.entered = asyncio.Event()
    async def execute(self, stmt):
        if "source_items" in str(stmt):
            self.entered.set(); await asyncio.Event().wait()
        return await super().execute(stmt)
    async def refresh(self, o): self.s.refresh(o)


@pytest.mark.asyncio
async def test_tick_cancelled_in_sync_phase_releases_slot_and_recovers(tmp_path):
    from app.application import source_sync_db
    eng, ids = _db(tmp_path, [("a", "rss", True)])
    with Session(eng) as s:
        st = _StallSession(s)
        t = asyncio.create_task(sch.run_due(st, now=NOW, fetch=lambda r: [_item("a", "hello world content one")], base=BASE))
        await asyncio.wait_for(st.entered.wait(), 5)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        await asyncio.sleep(0.02)
        assert ids["a"] not in source_sync_db._IN_FLIGHT and not sch._outstanding and not sch._state["running"]
        r = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=lambda r: [_item("a", "hello world content one")], base=BASE)
        assert r["succeeded"] == 1


@pytest.mark.asyncio
async def test_tick_fetch_failure_and_precancel_release_slot(tmp_path):
    from app.application import source_sync_db
    eng, ids = _db(tmp_path, [("a", "rss", True)])
    with Session(eng) as s:
        r = await sch.run_due(_SyncAsAsync(s), now=NOW, fetch=lambda row: (_ for _ in ()).throw(RuntimeError("x")), base=BASE)
        assert r["failed"] == 1 and ids["a"] not in source_sync_db._IN_FLIGHT
        t = asyncio.create_task(sch.run_due(_SyncAsAsync(s), now=NOW + timedelta(days=3), fetch=lambda row: [], base=BASE))
        t.cancel()                                    # cancelled before it ever started
        with pytest.raises(asyncio.CancelledError):
            await t
        await asyncio.sleep(0.02)
        assert ids["a"] not in source_sync_db._IN_FLIGHT and not sch._state["running"]


@pytest.mark.asyncio
async def test_route_cancelled_in_sync_phase_releases_slot(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.api import source_registrations as api
    from app.application import source_sync_db
    from app.infrastructure.database.session import get_session
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    eng, ids = _db(tmp_path, [("u", "rss", True)])
    monkeypatch.setattr(api.source_fetch, "fetch_document", lambda u: (
        b"<rss><channel><item><guid>1</guid><title>t</title><description>hello world content</description></item></channel></rss>", "application/rss+xml"))
    s = Session(eng)
    st = _StallSession(s)
    app = FastAPI(); app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: st
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        t = asyncio.create_task(ac.post(f"/api/source-registrations/{ids['u']}/sync"))
        await asyncio.wait_for(st.entered.wait(), 5)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        await asyncio.sleep(0.05)
        assert ids["u"] not in source_sync_db._IN_FLIGHT        # no worker left: the finally released it
    s.close()
