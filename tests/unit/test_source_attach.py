import importlib
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

import app.api.auth as auth_module
import app.main as main_module
from app.domain.source_suggestions import SourceItem, merge_official_sources
from app.infrastructure.database.session import get_session

PATH = "/api/publisher/sources/attach"
OK = SourceItem("الهيئة العامة للإحصاء", "https://www.gastat.gov.sa/news/permits", "t", "c")
OTHER = SourceItem("وزارة", "https://www.momah.gov.sa/a", "t", "c")
BLOG = SourceItem("مدونة", "https://blog.example.com/p", "t", "c")
AID = uuid.uuid4()


def test_merge_keeps_keys_dedups_and_does_not_mutate():
    base = {"k": 1, "needs_source": True, "official_sources": [{"name": "a", "url": "u1", "verified_at": "x"}]}
    new, added = merge_official_sources(base, [{"name": "n", "url": "u1"}, {"name": "m", "url": "u2"}], "T", True)
    assert base["needs_source"] is True and len(base["official_sources"]) == 1
    assert new["k"] == 1 and new["needs_source"] is False
    assert [s["url"] for s in new["official_sources"]] == ["u1", "u2"] and added == [{"name": "m", "url": "u2", "verified_at": "T"}]
    again, none = merge_official_sources(new, [{"name": "m", "url": "u2"}], "T2", True)
    assert none == [] and again == new


def test_merge_no_add_does_not_clear_needs_source():
    new, added = merge_official_sources({"needs_source": True}, [], "T", True)
    assert added == [] and new["needs_source"] is True


class FakeService:
    status = "DRAFT"
    meta = {"keep": "me", "needs_source": True}
    updates: list = []
    missing = False

    def __init__(self, _session): ...

    async def get(self, artifact_id):
        if FakeService.missing:
            raise LookupError("x")
        return {"review_status": FakeService.status, "metadata": dict(FakeService.meta)}

    async def update(self, artifact_id, content, metadata):
        assert content is None
        FakeService.updates.append(metadata)
        return {}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _client(monkeypatch, status="DRAFT", missing=False):
    for key in ("NASHR_AUTH_PASSWORD", "NASHR_AUTH_USERNAME", "NASHR_SESSION_SECRET"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NASHR_AUTH_PASSWORD", "secret-pw")
    importlib.reload(auth_module)
    importlib.reload(main_module)
    import app.api.publisher_engine as api

    FakeService.status, FakeService.updates, FakeService.missing = status, [], missing

    async def no_db():
        yield None

    async def items(_s):
        return [OK, OTHER]  # BLOG is never synced-and-official

    monkeypatch.setattr(api, "_source_items", items)
    monkeypatch.setattr(api, "GenericArtifactReviewService", FakeService)
    monkeypatch.setitem(main_module.app.dependency_overrides, get_session, no_db)
    return AsyncClient(transport=ASGITransport(app=main_module.app), base_url="https://test")


async def _login(c):
    r = await c.post("/api/auth/login", data={"username": "admin", "password": "secret-pw"}, follow_redirects=False)
    assert r.status_code == 303


@pytest.mark.anyio
async def test_requires_login(monkeypatch):
    async with _client(monkeypatch) as c:
        assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url]})).status_code == 401
    assert FakeService.updates == []


@pytest.mark.anyio
async def test_attach_on_draft_merges_and_server_names(monkeypatch):
    async with _client(monkeypatch) as c:
        await _login(c)
        r = await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url], "clear_needs_source": True})
        assert r.status_code == 200 and r.json()["unchanged"] is False
        saved = FakeService.updates[0]
        assert saved["keep"] == "me" and saved["needs_source"] is False
        assert saved["official_sources"][0]["name"] == OK.name and saved["official_sources"][0]["verified_at"]


@pytest.mark.anyio
@pytest.mark.parametrize("status", ["APPROVED", "REJECTED", None])
async def test_non_draft_is_409_and_untouched(monkeypatch, status):
    async with _client(monkeypatch, status=status) as c:
        await _login(c)
        assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url]})).status_code == 409
    assert FakeService.updates == []


@pytest.mark.anyio
async def test_unknown_or_secondary_url_is_422_and_missing_is_404(monkeypatch):
    async with _client(monkeypatch) as c:
        await _login(c)
        for u in (BLOG.url, "https://gov.sa.evil.com/x", "https://www.gastat.gov.sa/never-synced"):
            assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": [u]})).status_code == 422
        assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url, BLOG.url]})).status_code == 422
    assert FakeService.updates == []
    async with _client(monkeypatch, missing=True) as c:
        await _login(c)
        assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url]})).status_code == 404


@pytest.mark.anyio
async def test_idempotent_second_attach_writes_nothing(monkeypatch):
    async with _client(monkeypatch) as c:
        await _login(c)
        FakeService.meta = {"official_sources": [{"name": OK.name, "url": OK.url, "verified_at": "x"}], "needs_source": True}
        r = await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url], "clear_needs_source": True})
        FakeService.meta = {"keep": "me", "needs_source": True}
        assert r.status_code == 200 and r.json()["unchanged"] is True and FakeService.updates == []


@pytest.mark.anyio
async def test_validation(monkeypatch):
    async with _client(monkeypatch) as c:
        await _login(c)
        assert (await c.post(PATH, json={"artifact_id": "nope", "urls": [OK.url]})).status_code == 422
        assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": []})).status_code == 422
        assert (await c.post(PATH, json={"artifact_id": str(AID), "urls": [OK.url], "x": 1})).status_code == 422
