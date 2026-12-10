"""HTTP-level tests for the publisher preview endpoints (auth, validation, no persistence)."""
import importlib

import pytest
from httpx import ASGITransport, AsyncClient

import app.api.auth as auth_module
import app.main as main_module
from app.infrastructure.database.session import get_session

IDEAS = "/api/publisher/ideas/preview"
SERIES = "/api/publisher/series/preview"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _client(monkeypatch):
    for key in ("NASHR_AUTH_PASSWORD", "NASHR_AUTH_USERNAME", "NASHR_SESSION_SECRET"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NASHR_AUTH_PASSWORD", "secret-pw")
    importlib.reload(auth_module)
    importlib.reload(main_module)
    import app.api.publisher_engine as engine_api

    async def no_db():
        yield None

    async def corpus(_session):
        return [("c1", "نص قائم عن صب الأسقف الخرسانية والمعالجة")]

    monkeypatch.setattr(engine_api, "_corpus", corpus)
    monkeypatch.setitem(main_module.app.dependency_overrides, get_session, no_db)
    return AsyncClient(transport=ASGITransport(app=main_module.app), base_url="https://test")


async def _login(client):
    r = await client.post("/api/auth/login", data={"username": "admin", "password": "secret-pw"}, follow_redirects=False)
    assert r.status_code == 303


@pytest.mark.anyio
@pytest.mark.parametrize("path,body", [(IDEAS, {"topic": "x"}), (SERIES, {"central_idea": "x"})])
async def test_requires_login(monkeypatch, path, body):
    async with _client(monkeypatch) as client:
        assert (await client.post(path, json=body)).status_code == 401
        client.cookies.set("nashr_session", "AAAA.forged")
        assert (await client.post(path, json=body)).status_code == 401


@pytest.mark.anyio
async def test_ideas_ok_and_never_persists(monkeypatch):
    async with _client(monkeypatch) as client:
        await _login(client)
        r = await client.post(IDEAS, json={"topic": "صب الأسقف الخرسانية", "limit": 3})
        assert r.status_code == 200
        data = r.json()
        assert data["persisted"] is False and len(data["ideas"]) == 3
        assert all(i["needs_sources"] is True for i in data["ideas"])


@pytest.mark.anyio
async def test_series_ok_and_never_persists(monkeypatch):
    async with _client(monkeypatch) as client:
        await _login(client)
        r = await client.post(SERIES, json={"central_idea": "شراء أرض للبناء"})
        assert r.status_code == 200
        assert r.json()["persisted"] is False and r.json()["episode_count"] > 0


@pytest.mark.anyio
@pytest.mark.parametrize("path,body", [
    (IDEAS, {"topic": "س", "audiences": ["nope"]}),
    (IDEAS, {"topic": "س", "engines": ["nope"]}),
    (IDEAS, {"topic": "س", "limit": 999}),
    (IDEAS, {"topic": "س", "extra": 1}),
    (SERIES, {"central_idea": "س", "branches": ["nope"]}),
    (SERIES, {"central_idea": "س", "audience": "nope"}),
])
async def test_invalid_input_is_422(monkeypatch, path, body):
    async with _client(monkeypatch) as client:
        await _login(client)
        assert (await client.post(path, json=body)).status_code == 422


def test_corpus_read_is_bounded():
    import app.api.publisher_engine as engine_api
    assert 0 < engine_api.CORPUS_LIMIT <= 5000


@pytest.mark.anyio
async def test_preview_page_is_owner_only_and_not_cached(monkeypatch):
    import app.api.publisher_engine as engine_api
    from fastapi.responses import HTMLResponse

    monkeypatch.setattr(engine_api, "frontend_index_response", lambda: HTMLResponse("preview shell"))
    async with _client(monkeypatch) as client:
        path = "/publisher/preview"
        response = await client.get(path, headers={"Accept": "text/html"}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"
        await _login(client)
        response = await client.get(path, headers={"Accept": "text/html"})
        assert response.status_code == 200 and response.text == "preview shell"
        assert response.headers["cache-control"] == "no-store"
        monkeypatch.delenv("NASHR_AUTH_PASSWORD")
        assert (await client.get(path)).status_code == 401
