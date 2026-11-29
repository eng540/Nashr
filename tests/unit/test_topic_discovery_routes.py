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


@pytest.mark.asyncio
async def test_source_start_seed_is_bounded_visible_and_gated(monkeypatch):
    from app.application.topic_discovery import MAX_TEXT, SEED_UNITS, build_source_seed
    app, ix, eng = build(monkeypatch)
    got = {}

    class Spy(Fake):
        async def opportunities(self, topic):
            got["topic"] = topic
            return await super().opportunities(topic)
    app.dependency_overrides[get_provider] = lambda: Spy(_ops())
    async with client(app) as c:
        reg = (await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "s1", "display_name": "مصدر الطاقة"}, headers=H)).json()
        r = await c.post("/api/discovery/source-start", json={"registration_id": reg["id"]}, headers=H)
        assert r.json()["blocker"]["code"] == "source_has_no_units" and "topic" not in got        # no units: provider never called
        r = await c.post("/api/discovery/source-start", json={"registration_id": "00000000-0000-0000-0000-000000000000"}, headers=H)
        assert r.json()["blocker"]["code"] == "source_not_found"
    seed = build_source_seed("ع" * 400, ["ا" * 500] * 9)
    assert len(seed) <= MAX_TEXT and seed.count("|") == SEED_UNITS - 1
    assert build_source_seed("t", ["  a \n b  "]) == "t: a b" and build_source_seed("t", ["", "  "]) == ""


@pytest.mark.asyncio
async def test_source_start_uses_only_that_sources_newest_units_and_returns_seed(monkeypatch):
    app, ix, eng = build(monkeypatch)
    got = {}

    class Spy(Fake):
        async def opportunities(self, topic):
            got["topic"] = topic
            return await super().opportunities(topic)
    app.dependency_overrides[get_provider] = lambda: Spy(_ops())
    from sqlalchemy.orm import Session
    from app.infrastructure.database.models import SourceItemModel
    async with client(app) as c:
        with Session(eng) as s:
            reg_a = s.get(SourceItemModel, ix["i_a"]).registration_id
            reg_b = s.get(SourceItemModel, ix["i_b"]).registration_id
            text_a, text_b = s.get(SourceItemModel, ix["i_a"]).content, s.get(SourceItemModel, ix["i_b"]).content
        assert reg_a != reg_b
        await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 0, "span_end": 6}, headers=H)
        await c.post("/api/source-units", json={"item_id": str(ix["i_b"]), "unit_type": "fact", "span_start": 0, "span_end": 6}, headers=H)
        r = await c.post("/api/discovery/source-start", json={"registration_id": str(reg_a)}, headers=H)
        j = r.json()
        assert j["status"] == "ok" and j["seed"] == got["topic"]
        assert text_a[:6] != text_b[:6]
        assert text_a[:6] in j["seed"] and text_b[:6] not in j["seed"]


@pytest.mark.asyncio
async def test_source_start_gated_and_seed_is_the_newest_five_of_seven(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy.orm import Session
    from app.infrastructure.database.models import SourceItemModel, SourceUnitModel
    app, ix, eng = build(monkeypatch, auth=True)
    async with client(app) as c:
        assert (await c.post("/api/discovery/source-start", json={"registration_id": "00000000-0000-0000-0000-000000000000"}, headers=H)).status_code == 401
    app, ix, eng = build(monkeypatch)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN")
    async with client(app) as c:
        assert (await c.post("/api/discovery/source-start", json={"registration_id": "00000000-0000-0000-0000-000000000000"}, headers=H)).status_code == 503
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    got = {}

    class Spy(Fake):
        async def opportunities(self, topic):
            got["topic"] = topic
            return await super().opportunities(topic)
    app, ix, eng = build(monkeypatch)
    app.dependency_overrides[get_provider] = lambda: Spy(_ops())
    with Session(eng) as s:
        it = s.get(SourceItemModel, ix["i_a"]); reg = it.registration_id
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for n in range(7):
            u = SourceUnitModel(item_id=it.id, unit_type="fact", span_start=n, span_end=n + 3, text=f"وحدة{n}", item_sha256=it.content_sha256, created_at=base + timedelta(minutes=n))
            s.add(u)
        s.commit()
    async with client(app) as c:
        j = (await c.post("/api/discovery/source-start", json={"registration_id": str(reg)}, headers=H)).json()
    assert j["status"] == "ok"
    for n in (2, 3, 4, 5, 6):
        assert f"وحدة{n}" in j["seed"]
    for n in (0, 1):
        assert f"وحدة{n}" not in j["seed"]
    assert j["seed"].index("وحدة6") < j["seed"].index("وحدة2")   # newest first
