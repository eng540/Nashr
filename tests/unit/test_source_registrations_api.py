"""End-to-end Phase 1 journey: register -> sync/upload -> visible status -> failure -> re-sync.

Needs a scratch Postgres in NASHR_SCRATCH_DB_URL (never a real database); skipped otherwise.
The migration module is exercised by running its upgrade/downgrade against that scratch DB.
"""
import importlib.util
import os
import pathlib

import pytest
import pytest_asyncio

URL = os.getenv("NASHR_SCRATCH_DB_URL")
pytestmark = pytest.mark.skipif(not URL, reason="scratch DB not configured")

import os
os.environ.setdefault("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>مدونة</title>
<item><title>الاقتصاد الرقمي</title><link>https://example.org/a</link><guid>a1</guid>
<description>تحليل لنمو الاقتصاد الرقمي في المنطقة.</description></item>
<item><title>الطاقة المتجددة</title><link>https://example.org/b</link><guid>b1</guid>
<description>مشاريع الطاقة الشمسية.</description></item></channel></rss>""".encode()


def _migration():
    p = pathlib.Path(__file__).parents[2] / "alembic/versions/0090_source_registrations.py"
    spec = importlib.util.spec_from_file_location("m0090", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest_asyncio.fixture
async def client(monkeypatch):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import create_engine
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from fastapi import FastAPI
    from app.api import source_registrations as api
    from app.infrastructure.database.session import get_session

    eng = create_async_engine(URL)
    mig = _migration()

    def run_mig(conn, fn):
        with Operations.context(MigrationContext.configure(conn)):
            fn()
    async with eng.begin() as c:
        await c.run_sync(lambda conn: run_mig(conn, mig.upgrade))
    factory = async_sessionmaker(eng, expire_on_commit=False)

    async def override():
        async with factory() as s:
            yield s
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[get_session] = override
    monkeypatch.setattr(api.source_fetch, "assert_public_url", lambda u: None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        yield ac, api
    async with eng.begin() as c:
        await c.run_sync(lambda conn: run_mig(conn, mig.downgrade))
    await eng.dispose()


@pytest.mark.asyncio
async def test_full_cycle_arabic(client):
    ac, api = client
    r = await ac.post("/api/source-registrations", json={"connector_kind": "rss", "locator": "https://example.org/feed", "display_name": "مدونة"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert (await ac.post("/api/source-registrations", json={"connector_kind": "rss", "locator": "https://example.org/feed"})).status_code == 409
    assert (await ac.post("/api/source-registrations", json={"connector_kind": "ftp", "locator": "x"})).status_code == 422

    api.source_fetch.fetch_document = lambda u: (RSS, 'application/rss+xml')
    s = await ac.post(f"/api/source-registrations/{rid}/sync")
    assert s.status_code == 200, s.text
    listing = (await ac.get("/api/source-registrations")).json()
    assert listing[0]["item_count"] == 2 and listing[0]["last_sync_status"] != "NEVER_RUN"
    first_status = listing[0]["last_sync_status"]

    # idempotent re-sync keeps item count
    await ac.post(f"/api/source-registrations/{rid}/sync")
    assert (await ac.get("/api/source-registrations")).json()[0]["item_count"] == 2

    # upstream failure is visible, items kept
    def boom(u):
        raise ValueError("upstream down")
    api.source_fetch.fetch_document = boom
    f = await ac.post(f"/api/source-registrations/{rid}/sync")
    assert f.status_code == 200
    row = (await ac.get("/api/source-registrations")).json()[0]
    assert row["last_error"] and row["consecutive_failures"] == 1 and row["item_count"] == 2
    assert row["last_sync_status"] != first_status

    # upstream drops an item -> flagged, not deleted
    one = RSS.replace("<item><title>الطاقة المتجددة</title><link>https://example.org/b</link><guid>b1</guid>\n<description>مشاريع الطاقة الشمسية.</description></item>".encode(), b"")
    api.source_fetch.fetch_document = lambda u: (one, 'application/rss+xml')
    await ac.post(f"/api/source-registrations/{rid}/sync")
    row = (await ac.get("/api/source-registrations")).json()[0]
    assert row["item_count"] == 2 and row["missing_upstream_count"] == 1


@pytest.mark.asyncio
async def test_text_upload_arabic(client):
    ac, _ = client
    r = await ac.post("/api/source-registrations", json={"connector_kind": "text", "locator": "note-1", "display_name": "ملاحظة"})
    rid = r.json()["id"]
    up = await ac.post(f"/api/source-registrations/{rid}/upload", files={"file": ("n.txt", "نص عربي للتجربة".encode(), "text/plain")})
    assert up.status_code == 200, up.text
    assert (await ac.get("/api/source-registrations")).json()[0]["item_count"] == 1
