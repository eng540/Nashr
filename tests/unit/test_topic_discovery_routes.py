"""Topic-start route through the REAL app. FIXTURE providers only. Outage must not break source import/bank."""
import pytest
from app.api.topic_discovery import get_provider
from tests.unit.test_source_units_routes import H, build, client
from tests.unit.test_topic_discovery import Fake, _ops


@pytest.mark.asyncio
async def test_default_is_ui_blocker_and_outage_leaves_import_and_bank_working(monkeypatch):
    app, ix, eng = build(monkeypatch)
    async with client(app) as c:
        r = await c.post("/api/discovery/topic-start", json={"topic": "الطاقة"}, headers=H)
        assert r.status_code == 200 and r.json()["status"] == "blocked" and r.json()["blocker"]["code"] == "provider_not_configured"
        app.dependency_overrides[get_provider] = lambda: Fake(exc=RuntimeError("down"))
        r = await c.post("/api/discovery/topic-start", json={"topic": "الطاقة"}, headers=H)
        assert r.status_code == 200 and r.json()["blocker"]["code"] == "provider_unavailable"
        # import (upload), bank (units) still work during the outage
        reg = (await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "d1", "display_name": "d"}, headers=H)).json()
        up = await c.post(f"/api/source-registrations/{reg['id']}/upload", files={"file": ("a.txt", "نص قصير للاختبار هنا".encode(), "text/plain")}, headers=H)
        assert up.status_code == 200 and up.json()["counts"]["NEW"] == 1
        r = await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 0, "span_end": 5}, headers=H)
        assert r.status_code == 201
        app.dependency_overrides[get_provider] = lambda: Fake(_ops())
        r = await c.post("/api/discovery/topic-start", json={"topic": "الطاقة"}, headers=H)
        assert r.json()["status"] == "ok" and len(r.json()["opportunities"]) == 5


@pytest.mark.asyncio
async def test_topic_route_gated(monkeypatch):
    app, ix, eng = build(monkeypatch, auth=True)
    async with client(app) as c:
        assert (await c.post("/api/discovery/topic-start", json={"topic": "x"}, headers=H)).status_code == 401
    app, ix, eng = build(monkeypatch)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN")
    async with client(app) as c:
        assert (await c.post("/api/discovery/topic-start", json={"topic": "x"}, headers=H)).status_code == 503


@pytest.mark.asyncio
async def test_malformed_and_oversized_provider_output_http_200_blocker_no_leak(monkeypatch):
    from app.application.topic_discovery import Opportunity, SourceRef
    app, ix, eng = build(monkeypatch)
    big = [Opportunity("q%d" % i, "x" * 5_000_000, (SourceRef("m", "https://a.test"),)) for i in range(5)]
    async with client(app) as c:
        for prov in (Fake("text"), Fake([Opportunity("q%d" % i, "r", ("https://a.test",)) for i in range(5)]), Fake(big)):
            app.dependency_overrides[get_provider] = lambda p=prov: p
            r = await c.post("/api/discovery/topic-start", json={"topic": "t"}, headers=H)
            assert r.status_code == 200 and r.json()["status"] == "blocked" and len(r.content) < 1000


@pytest.mark.asyncio
async def test_padded_question_http_blocker_small(monkeypatch):
    from app.application.topic_discovery import Opportunity
    app, ix, eng = build(monkeypatch)
    items = _ops(); items[0] = Opportunity(" " * 5_000_000 + "q؟", "r", items[0].sources)
    app.dependency_overrides[get_provider] = lambda: Fake(items)
    async with client(app) as c:
        r = await c.post("/api/discovery/topic-start", json={"topic": "t"}, headers=H)
        assert r.status_code == 200 and r.json()["status"] == "blocked" and len(r.content) < 1000
