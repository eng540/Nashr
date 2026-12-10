import importlib

import pytest
from httpx import ASGITransport, AsyncClient

import app.api.auth as auth_module
import app.main as main_module
from app.domain.source_suggestions import SourceItem, is_official_url, suggest_sources
from app.infrastructure.database.session import get_session

PATH = "/api/publisher/sources/suggest"
GASTAT = SourceItem("الهيئة العامة للإحصاء", "https://www.stats.gov.sa/x", "x", "")  # official host, but no matching text
OK = SourceItem("الهيئة العامة للإحصاء", "https://www.stats.gov.sa/news/permits", "رخص البناء الربع الأول",
                "بلغ عدد رخص البناء الصادرة ١٢٣٤ رخصة خلال الربع الأول")
SECONDARY = SourceItem("مدونة", "https://blog.example.com/permits", "رخص البناء", "رخص البناء 1234")
FAKE = SourceItem("تقليد", "https://gov.sa.evil.com/permits", "رخص البناء", "رخص البناء 1234")


@pytest.mark.parametrize("url,ok", [
    ("https://www.stats.gov.sa/a", True), ("https://gov.sa", True), ("https://sbc.gov.sa/x", True),
    ("https://blog.example.com", False), ("https://gov.sa.evil.com", False), ("https://evilgov.sa", False),
    ("https://www.stats.gov.sa/ar/w/cci", True), ("https://sce.org.sa/x", False),
    ("https://www.saudieng.sa/", False), ("ftp://gov.sa/x", False), ("", False), ("not a url", False),
])
def test_official_gate(url, ok):
    assert is_official_url(url) is ok


def test_only_official_and_digits_folded():
    res = suggest_sources("عدد رخص البناء 1234", [SECONDARY, FAKE, GASTAT, OK])
    assert [r["url"] for r in res] == [OK.url]
    top = [r for r in res if r["url"] == OK.url][0]
    assert "1234" in top["matched_terms"] and top["score"] > 0


def test_empty_and_no_match_and_deterministic():
    assert suggest_sources("", [OK]) == []
    assert suggest_sources("في من على", [OK]) == []
    assert suggest_sources("حديد التسليح", [OK]) == []
    a = suggest_sources("رخص البناء", [OK, OK]); b = suggest_sources("رخص البناء", [OK, OK])
    assert a == b and len(a) <= 5


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _client(monkeypatch, items):
    for key in ("NASHR_AUTH_PASSWORD", "NASHR_AUTH_USERNAME", "NASHR_SESSION_SECRET"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NASHR_AUTH_PASSWORD", "secret-pw")
    importlib.reload(auth_module)
    importlib.reload(main_module)
    import app.api.publisher_engine as api

    async def no_db():
        yield None

    async def fake_items(_s):
        return items

    monkeypatch.setattr(api, "_source_items", fake_items)
    monkeypatch.setitem(main_module.app.dependency_overrides, get_session, no_db)
    return AsyncClient(transport=ASGITransport(app=main_module.app), base_url="https://test")


@pytest.mark.anyio
async def test_requires_login(monkeypatch):
    async with _client(monkeypatch, [OK]) as c:
        assert (await c.post(PATH, json={"queries": ["رخص"]})).status_code == 401


@pytest.mark.anyio
async def test_suggest_ok_validation_and_no_persist(monkeypatch):
    async with _client(monkeypatch, [OK]) as c:
        r = await c.post("/api/auth/login", data={"username": "admin", "password": "secret-pw"}, follow_redirects=False)
        assert r.status_code == 303
        r = await c.post(PATH, json={"queries": ["رخص البناء", "لا شيء مطابق هنا"]})
        d = r.json()
        assert r.status_code == 200 and d["persisted"] is False
        assert d["results"][0]["suggestions"][0]["url"] == OK.url and d["results"][1]["suggestions"] == []
        assert (await c.post(PATH, json={"queries": []})).status_code == 422
        assert (await c.post(PATH, json={"queries": ["x"] * 21})).status_code == 422
        assert (await c.post(PATH, json={"queries": ["x"], "extra": 1})).status_code == 422


def test_dead_hosts_are_not_listed():
    from app.domain.source_suggestions import OFFICIAL_DOMAINS
    assert "sce.org.sa" not in OFFICIAL_DOMAINS and "gastat.gov.sa" not in OFFICIAL_DOMAINS
