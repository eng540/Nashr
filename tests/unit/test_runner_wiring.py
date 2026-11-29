"""App lifespan wiring of the source sync runner: default OFF, isolated (no DB, no network, no real tick)."""
import asyncio
import pytest
from fastapi import FastAPI
from app import main as m
from app.application import source_scheduler as sch


@pytest.fixture
def isolated(monkeypatch):
    async def none(): return []
    async def idle(): await asyncio.sleep(3600)
    monkeypatch.setattr(m, "recover_stale_jobs", none); monkeypatch.setattr(m, "recover_stale_production_jobs", none)
    monkeypatch.setattr(m, "recover_stale_schedule_items", none); monkeypatch.setattr(m, "run_schedule_trigger", idle)
    seen = {"started": 0}
    orig = sch.SourceSyncRunner.start
    async def spy(self):
        seen["started"] += 1
        self._sleep = lambda s: asyncio.sleep(3600)       # never tick for real
        self._factory = None
        self._task = asyncio.create_task(asyncio.sleep(3600))
    monkeypatch.setattr(sch.SourceSyncRunner, "start", spy)
    return seen


@pytest.mark.asyncio
async def test_app_lifespan_default_off_starts_no_runner(monkeypatch, isolated):
    monkeypatch.delenv("NASHR_SOURCE_SCHEDULER", raising=False)
    app = FastAPI(lifespan=m.lifespan)
    async with app.router.lifespan_context(app): pass
    assert isolated["started"] == 0


@pytest.mark.asyncio
async def test_app_lifespan_flag_on_starts_one_runner_and_stops_it(monkeypatch, isolated):
    monkeypatch.setenv("NASHR_SOURCE_SCHEDULER", "1")
    app = FastAPI(lifespan=m.lifespan)
    before = {t for t in asyncio.all_tasks()}
    async with app.router.lifespan_context(app):
        assert isolated["started"] == 1
    await asyncio.sleep(0)
    assert {t for t in asyncio.all_tasks() if not t.done()} <= before | {asyncio.current_task()}


@pytest.mark.asyncio
async def test_flag_value_other_than_1_stays_off(monkeypatch, isolated):
    for v in ("0", "true", "yes", ""):
        monkeypatch.setenv("NASHR_SOURCE_SCHEDULER", v)
        async with FastAPI(lifespan=m.lifespan).router.lifespan_context(FastAPI(lifespan=m.lifespan)): pass
    assert isolated["started"] == 0
