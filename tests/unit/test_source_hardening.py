"""Review-driven hardening tests (delta 2): no real DB, no network beyond localhost."""
import io
import socket
import threading
import time
import zipfile
from types import SimpleNamespace

import pytest

from app.application import source_fetch
from app.application.source_connectors import documents
from app.application.source_connectors.encoding import decode_bytes, sniff_declared
from app.domain.source_ingest import ImportedItem


# ---- archive caps: the stream count is what stops a bomb, not the header precheck
def _bomb(n=60_000_000):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xhtml", "<p>" + "a" * n + "</p>")
    return buf.getvalue()


def test_stream_cap_alone_rejects_honest_bomb(monkeypatch):
    monkeypatch.setattr(documents, "_header_precheck", lambda infos: None)  # precheck disabled
    with pytest.raises(ValueError, match="exceeds cap|ratio"):
        documents.check_zip_safe(_bomb())


def test_stream_cap_mutation_is_detected(monkeypatch):
    """Negative control: with the stream caps raised and the precheck off, the bomb passes."""
    monkeypatch.setattr(documents, "_header_precheck", lambda infos: None)
    monkeypatch.setattr(documents, "MAX_UNCOMPRESSED", 10**12)
    monkeypatch.setattr(documents, "MAX_RATIO", 10**9)
    documents.check_zip_safe(_bomb(5_000_000))  # passes only because caps were raised


def test_ratio_cap_alone(monkeypatch):
    monkeypatch.setattr(documents, "_header_precheck", lambda infos: None)
    monkeypatch.setattr(documents, "MAX_UNCOMPRESSED", 10**12)
    with pytest.raises(ValueError, match="ratio"):
        documents.check_zip_safe(_bomb(5_000_000))


# ---- URL validation
@pytest.mark.parametrize("url", [
    "http://user:pw@example.org/", "https://a@example.org/", "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:10.0.0.1]/", "http://0.0.0.0/", "http://100.64.0.1/", "http://192.168.1.1/",
    "http://localhost/",
])
def test_url_rejected(url):
    with pytest.raises(ValueError):
        source_fetch.resolve_public(url)


def test_total_deadline_stops_slow_drip(monkeypatch):
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        c, _ = srv.accept()
        c.recv(4096)
        c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
        try:
            for _ in range(200):
                c.sendall(b"x"); time.sleep(0.2)
        except OSError:
            pass
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setattr(source_fetch, "resolve_public", lambda u: "127.0.0.1")
    t = time.monotonic()
    with pytest.raises(ValueError, match="deadline"):
        source_fetch.fetch_document(f"http://example.test:{port}/", deadline_s=1.5)
    assert time.monotonic() - t < 5


# ---- charset
def test_charset_handling():
    ar = "نص عربي"
    assert decode_bytes(ar.encode("utf-8")) == ar
    assert decode_bytes(ar.encode("cp1256"), "windows-1256") == ar
    assert decode_bytes(ar.encode("utf-16")) == ar
    with pytest.raises(ValueError):
        decode_bytes(ar.encode("cp1256"))  # undeclared: explicit error, not garble
    with pytest.raises(ValueError):
        decode_bytes(b"abc", "x-unknown-zz")
    with pytest.raises(ValueError):
        decode_bytes(ar.encode("utf-8"), "shift_jis")  # supported-list only
    assert sniff_declared(b"<html><meta charset='windows-1256'>", None) == "windows-1256"
    assert sniff_declared(b"x", "text/html; charset=UTF-8") == "UTF-8"


# ---- DB logic with a fake session (no database of any kind)
class FakeSession:
    def __init__(self, reg, items, fail_commit_once=False):
        self.reg, self.items, self.added = reg, list(items), []
        self.fail = fail_commit_once; self.rolled = 0; self.commits = 0

    async def execute(self, _q):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self.items))

    def add(self, m): self.added.append(m)

    async def commit(self):
        if self.fail:
            self.fail = False
            raise RuntimeError("duplicate key https://secret.example/x?token=abc")
        self.commits += 1

    async def rollback(self): self.rolled += 1; self.added.clear()
    async def get(self, _m, _id): return self.reg


def _reg():
    from app.infrastructure.database.models import SourceRegistrationModel
    return SourceRegistrationModel(id=__import__("uuid").uuid4(), connector_kind="rss", locator="x",
        display_name="x", consecutive_failures=0, last_item_count=0, last_sync_status="NEVER_RUN", active=True)


def _item_model(reg, ext, sha, missing):
    from app.infrastructure.database.models import SourceItemModel
    return SourceItemModel(id=__import__("uuid").uuid4(), registration_id=reg.id, external_id=ext, title="t",
        content="c", content_sha256=sha, mime_type="text/plain", missing_upstream=missing)


@pytest.mark.asyncio
async def test_missing_flag_clears_when_item_returns_unchanged():
    from app.application.source_sync_db import sync_registration
    reg = _reg(); m = _item_model(reg, "a", "h1", True)
    s = FakeSession(reg, [m])
    counts = await sync_registration(s, reg, lambda: [ImportedItem("a", "t", "c", "h1")])
    assert counts["UNCHANGED"] == 1 and m.missing_upstream is False and reg.last_sync_status == "SUCCESS"


@pytest.mark.asyncio
async def test_missing_flag_set_then_failure_rolls_back_with_static_status():
    from app.application.source_sync_db import sync_registration
    reg = _reg(); m = _item_model(reg, "a", "h1", False)
    s = FakeSession(reg, [m], fail_commit_once=True)
    out = await sync_registration(s, reg, lambda: [])
    assert s.rolled == 1 and reg.last_sync_status == "FAILED" and reg.consecutive_failures == 1
    assert reg.last_error == "sync failed (RuntimeError)"
    assert "secret" not in reg.last_error and "token" not in reg.last_error and "secret" not in str(out)


@pytest.mark.asyncio
async def test_fetch_error_text_is_static():
    from app.application.source_sync_db import sync_registration
    reg = _reg(); s = FakeSession(reg, [])
    def boom(): raise ValueError("bad https://u:p@host/feed")
    await sync_registration(s, reg, boom)
    assert reg.last_error == "sync failed (ValueError)"


@pytest.mark.asyncio
async def test_long_external_id_hashed_not_clamped():
    from app.application.source_sync_db import MAX_ID_LEN, stable_external_id, sync_registration
    a, b = "u" * 600 + "1", "u" * 600 + "2"
    assert stable_external_id(a) != stable_external_id(b) and len(stable_external_id(a)) <= MAX_ID_LEN
    assert stable_external_id("short") == "short"
    reg = _reg(); s = FakeSession(reg, [])
    c = await sync_registration(s, reg, lambda: [ImportedItem(a, "t", "c1", "h1"), ImportedItem(b, "t", "c2", "h2")])
    assert c["NEW"] == 2 and len({m.external_id for m in s.added}) == 2


# ---- API fails closed without auth
@pytest.mark.asyncio
async def test_api_fails_closed_without_auth(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.api import source_registrations as api
    from app.infrastructure.database.session import get_session
    monkeypatch.delenv("NASHR_AUTH_PASSWORD", raising=False)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", raising=False)
    app = FastAPI(); app.include_router(api.router)
    async def none():
        yield None
    app.dependency_overrides[get_session] = none
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        for method, path in (("get", "/api/source-registrations"), ("post", "/api/source-registrations")):
            r = await getattr(ac, method)(path)
            assert r.status_code == 503, (method, r.status_code)
    monkeypatch.setenv("NASHR_AUTH_PASSWORD", "x")
    assert api.require_gate_or_explicit_open() is None
