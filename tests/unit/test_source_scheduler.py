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
        if p.name != "source_scheduler.py":
            assert "source_scheduler" not in p.read_text(), p   # nothing imports/starts it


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
        assert r1 == {"due_selected": 2, "succeeded": 1, "failed": 1, "active_scanned": 3}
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
