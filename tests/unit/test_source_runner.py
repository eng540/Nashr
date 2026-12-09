import asyncio
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.application import source_scheduler as sch
from app.application import source_sync_db
from app.infrastructure.database.models import SourceRegistrationModel
from tests.unit.test_source_scheduler import _SyncAsAsync, _db, _item

T0 = datetime.now(timezone.utc)   # sync stamps real "now", so the controlled clock starts there
BASE = timedelta(hours=1)


def _factory(eng, fail_first=False):
    state = {"n": 0}

    @asynccontextmanager
    async def f():
        state["n"] += 1
        if fail_first and state["n"] == 1:
            raise RuntimeError("db down secret-dsn")
        s = Session(eng)
        try:
            yield _SyncAsAsync(s)
        finally:
            s.close()
    return f


class Ticker:
    """Controlled sleep: each runner sleep blocks until the test releases one tick."""
    def __init__(self):
        self.q, self.sleeping = asyncio.Queue(), asyncio.Event()
    async def sleep(self, _):
        self.sleeping.set()
        await self.q.get()
    async def step(self):
        self.sleeping.clear()
        await self.q.put(1)
        await asyncio.wait_for(self.sleeping.wait(), 5)


@pytest.mark.asyncio
async def test_default_off_creates_no_task_and_no_runner(monkeypatch, tmp_path):
    monkeypatch.delenv("NASHR_SOURCE_SCHEDULER", raising=False)
    eng, _ = _db(tmp_path, [("a", "rss", True)])
    before = len(asyncio.all_tasks())
    app = FastAPI(lifespan=lambda a: sch.runner_lifespan(_factory(eng), fetch=lambda r: 1 / 0))
    async with app.router.lifespan_context(app):
        assert len(asyncio.all_tasks()) == before
    with Session(eng) as s:
        assert s.query(SourceRegistrationModel).one().last_sync_status == "NEVER_RUN"


@pytest.mark.asyncio
async def test_controlled_clock_ticks_sync_when_due_only_and_shutdown_is_clean(monkeypatch, tmp_path):
    monkeypatch.setenv("NASHR_SOURCE_SCHEDULER", "1")
    eng, ids = _db(tmp_path, [("a", "rss", True), ("file", "text", True)])
    clock, calls, tk = {"now": T0}, [], Ticker()

    def fetch(row):
        calls.append((row.display_name, clock["now"]))
        return [_item("x", "hello world content one")]
    @asynccontextmanager
    async def lifespan(a):
        # Newer FastAPI requires a lifespan to yield a mapping or None, not the runner.
        async with sch.runner_lifespan(
                _factory(eng), fetch=fetch, clock=lambda: clock["now"], sleep=tk.sleep, base=BASE, period_s=1):
            yield None
    app = FastAPI(lifespan=lifespan)
    before = len(asyncio.all_tasks())
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(tk.sleeping.wait(), 5)             # tick 1 done: never-run source synced
        assert [c[0] for c in calls] == ["a"]
        clock["now"] = T0 + timedelta(minutes=30)
        await tk.step()                                          # not due yet
        assert len(calls) == 1
        clock["now"] = T0 + timedelta(hours=2)
        await tk.step()                                          # due again
        assert len(calls) == 2
    assert len(asyncio.all_tasks()) == before                   # loop task gone after shutdown
    assert not sch._outstanding and not source_sync_db._IN_FLIGHT
    with Session(eng) as s:                                      # file source never fetched
        assert s.get(SourceRegistrationModel, ids["file"]).last_sync_status == "NEVER_RUN"


@pytest.mark.asyncio
async def test_shutdown_waits_for_running_fetch_thread_then_frees_everything(monkeypatch, tmp_path):
    monkeypatch.setenv("NASHR_SOURCE_SCHEDULER", "1")
    eng, ids = _db(tmp_path, [("a", "rss", True)])
    started, go = threading.Event(), threading.Event()

    def blocking(row):
        started.set(); go.wait(5)
        return [_item("x", "hello world content one")]
    runner = sch.SourceSyncRunner(_factory(eng), fetch=blocking, clock=lambda: T0, sleep=Ticker().sleep, base=BASE)
    await runner.start()
    for _ in range(200):
        if started.is_set():
            break
        await asyncio.sleep(0.01)
    assert started.is_set()
    stopper = asyncio.create_task(runner.stop())
    await asyncio.sleep(0.1)
    assert not stopper.done()                                   # stop() is waiting on the live worker
    assert ids["a"] in source_sync_db._IN_FLIGHT                # slot still held
    go.set()
    await asyncio.wait_for(stopper, 10)
    await asyncio.sleep(0.05)
    assert not sch._outstanding and ids["a"] not in source_sync_db._IN_FLIGHT and not sch._state["running"]
    await runner.stop()                                          # idempotent


@pytest.mark.asyncio
async def test_tick_failure_does_not_kill_loop_and_logs_class_only(monkeypatch, tmp_path, caplog):
    eng, _ = _db(tmp_path, [("a", "rss", True)])
    tk = Ticker()
    runner = sch.SourceSyncRunner(_factory(eng, fail_first=True), fetch=lambda r: [_item("x", "hello world content one")],
                                  clock=lambda: T0, sleep=tk.sleep, base=BASE)
    await runner.start()
    await asyncio.wait_for(tk.sleeping.wait(), 5)
    assert runner.errors == 1 and runner.ticks == 0
    await tk.step()
    assert runner.ticks == 1                                     # recovered on the next tick
    await runner.stop()
    assert "secret-dsn" not in caplog.text and "RuntimeError" in caplog.text


def test_period_floor():
    r = sch.SourceSyncRunner(None, period_s=1)
    assert r.period_s == sch.MIN_PERIOD_S


@pytest.mark.asyncio
async def test_stop_timeout_is_reported_and_slot_stays_held_until_thread_ends(monkeypatch, tmp_path):
    monkeypatch.setattr(sch, "STOP_WAIT_S", 0.1)
    eng, ids = _db(tmp_path, [("a", "rss", True)])
    started, go = threading.Event(), threading.Event()

    def blocking(row):
        started.set(); go.wait(5)
        return [_item("x", "hello world content one")]
    runner = sch.SourceSyncRunner(_factory(eng), fetch=blocking, clock=lambda: T0, sleep=Ticker().sleep, base=BASE)
    await runner.start()
    for _ in range(200):
        if started.is_set():
            break
        await asyncio.sleep(0.01)
    r = await runner.stop()
    assert r == {"clean": False, "workers_remaining": 1}                          # timed out: reported, not assured
    assert sch._outstanding and ids["a"] in source_sync_db._IN_FLIGHT   # permit NOT released while thread lives
    assert not source_sync_db.try_acquire(ids["a"])
    assert await sch.run_due(_SyncAsAsync(Session(eng)), now=T0, fetch=blocking, base=BASE) == {"skipped": "tick already running"}
    go.set()
    for _ in range(200):
        if not sch._outstanding and ids["a"] not in source_sync_db._IN_FLIGHT:
            break
        await asyncio.sleep(0.02)
    assert not sch._outstanding and ids["a"] not in source_sync_db._IN_FLIGHT
    assert await runner.stop() == {"clean": True, "workers_remaining": 0}


@pytest.mark.asyncio
async def test_external_cancellation_of_stop_is_not_swallowed(monkeypatch, tmp_path):
    eng, _ = _db(tmp_path, [("a", "rss", True)])
    started, go = threading.Event(), threading.Event()

    def blocking(row):
        started.set(); go.wait(5)
        return [_item("x", "hello world content one")]
    runner = sch.SourceSyncRunner(_factory(eng), fetch=blocking, clock=lambda: T0, sleep=Ticker().sleep, base=BASE)
    await runner.start()
    for _ in range(200):
        if started.is_set():
            break
        await asyncio.sleep(0.01)
    stopper = asyncio.create_task(runner.stop())
    await asyncio.sleep(0.1)                       # stop() is now waiting on the live worker
    stopper.cancel()
    with pytest.raises(asyncio.CancelledError):    # the caller's cancellation reaches the caller
        await stopper
    go.set()
    for _ in range(200):
        if not sch._outstanding:
            break
        await asyncio.sleep(0.02)
    assert (await runner.stop())["clean"] is True


@pytest.mark.asyncio
async def test_stop_swallows_only_its_own_loop_cancellation(tmp_path):
    eng, _ = _db(tmp_path, [("a", "rss", True)])
    tk = Ticker()
    runner = sch.SourceSyncRunner(_factory(eng), fetch=lambda r: [], clock=lambda: T0, sleep=tk.sleep, base=BASE)
    await runner.start()
    await asyncio.wait_for(tk.sleeping.wait(), 5)
    assert await runner.stop() == {"clean": True, "workers_remaining": 0}   # no CancelledError leaks out


@pytest.mark.asyncio
async def test_external_cancel_while_awaiting_loop_task_is_not_swallowed(monkeypatch, tmp_path):
    eng, _ = _db(tmp_path, [("a", "rss", True)])
    winding_down, in_tick = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def slow_exit():
        s = Session(eng)
        try:
            yield _SyncAsAsync(s)
        finally:
            winding_down.set()
            await asyncio.shield(asyncio.sleep(0.5))   # the loop task needs a while to wind down after its cancel
            s.close()

    async def parked_run_due(*a, **k):
        in_tick.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(sch, "run_due", parked_run_due)
    r = sch.SourceSyncRunner(slow_exit, clock=lambda: T0, sleep=Ticker().sleep, base=BASE)
    await r.start()
    await asyncio.wait_for(in_tick.wait(), 5)
    stopper = asyncio.create_task(r.stop())
    await asyncio.wait_for(winding_down.wait(), 5)     # stop() is now awaiting the winding-down loop task
    stopper.cancel()
    with pytest.raises(asyncio.CancelledError):        # the caller's own cancellation reaches the caller
        await stopper
    await asyncio.sleep(0.6)
