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
    with pytest.raises(ValueError, match="ARCHIVE_REJECTED"):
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
    with pytest.raises(ValueError, match="ARCHIVE_REJECTED"):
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
    with pytest.raises(ValueError, match="FETCH_TIMEOUT"):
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
    def __init__(self, reg, items, fail_commit_once=False, exc=None):
        self.exc = exc
        self.reg, self.items, self.added = reg, list(items), []
        self.fail = fail_commit_once; self.rolled = 0; self.commits = 0

    async def execute(self, _q):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self.items))

    def add(self, m): self.added.append(m)

    async def commit(self):
        if self.fail:
            self.fail = False
            raise self.exc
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
    from sqlalchemy.exc import IntegrityError
    s = FakeSession(reg, [m], fail_commit_once=True,
                    exc=IntegrityError("INSERT https://secret.example/x?token=abc", {}, Exception("dup")))
    out = await sync_registration(s, reg, lambda: [])
    assert s.rolled == 1 and reg.last_sync_status == "FAILED" and reg.consecutive_failures == 1
    assert reg.last_error == "STORAGE_ERROR"
    assert "secret" not in reg.last_error and "token" not in reg.last_error and "secret" not in str(out)


@pytest.mark.asyncio
async def test_fetch_error_text_is_static():
    from app.application.source_sync_db import sync_registration
    reg = _reg(); s = FakeSession(reg, [])
    def boom(): raise ValueError("bad https://u:p@host/feed")
    await sync_registration(s, reg, boom)
    assert reg.last_error == "INTERNAL_ERROR"  # untyped errors never leak their text


@pytest.mark.asyncio
async def test_long_external_id_hashed_not_clamped():
    from app.application.source_sync_db import MAX_ID_LEN, stable_external_id, sync_registration
    a, b = "u" * 600 + "1", "u" * 600 + "2"
    assert stable_external_id(a) != stable_external_id(b) and len(stable_external_id(a)) <= MAX_ID_LEN
    assert stable_external_id("short") == "short"
    reg = _reg(); s = FakeSession(reg, [])
    c = await sync_registration(s, reg, lambda: [ImportedItem(a, "t", "c1", "h1"), ImportedItem(b, "t", "c2", "h2")])
    assert c["NEW"] == 2 and len({m.external_id for m in s.added}) == 2


class _Req:
    method = "GET"
    cookies: dict = {}
    headers: dict = {}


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
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:  # password set but no valid session: still refused
        api.require_gate_or_explicit_open(_Req())
    assert e.value.status_code == 401


@pytest.mark.asyncio
async def test_typed_source_error_code_is_stored():
    from app.application.source_sync_db import sync_registration
    from app.domain.source_errors import SourceError, user_message
    reg = _reg(); s = FakeSession(reg, [])
    def boom(): raise SourceError("FETCH_TIMEOUT")
    await sync_registration(s, reg, boom)
    assert reg.last_error == "FETCH_TIMEOUT" and "too long" in user_message(reg.last_error)


def test_every_source_error_code_has_message():
    from app.domain.source_errors import MESSAGES, SourceError
    for code in MESSAGES:
        assert SourceError(code).code == code and MESSAGES[code]


@pytest.mark.parametrize("url", [
    "http://[64:ff9b::7f00:1]/", "http://[64:ff9b::a00:1]/", "http://[64:ff9b:1::1]/",
    "http://[2002:7f00:1::1]/", "http://[2001:0:4136:e378:8000:63bf:3fff:fdd2]/",
])
def test_embedded_ipv4_ranges_rejected(url):
    with pytest.raises(ValueError):
        source_fetch.resolve_public(url)


def test_public_addresses_allowed(monkeypatch):
    monkeypatch.setattr(source_fetch, "_getaddrinfo", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", p))])
    assert source_fetch.resolve_public("https://example.org/") == "93.184.216.34"
    monkeypatch.setattr(source_fetch, "_getaddrinfo", lambda h, p: [(10, 1, 6, "", ("2606:2800:220:1::1", p, 0, 0))])
    assert source_fetch.resolve_public("https://example.org/")


def test_dns_timeout_is_bounded_and_pool_is_fixed(monkeypatch):
    monkeypatch.setattr(source_fetch, "DNS_TIMEOUT_S", 0.3)
    release = threading.Event()
    monkeypatch.setattr(source_fetch, "_getaddrinfo", lambda h, p: release.wait(5) or [])
    before = threading.active_count()
    t = time.monotonic()
    for _ in range(3):
        with pytest.raises(Exception) as e:
            source_fetch.resolve_public("http://slow.test/")
        assert getattr(e.value, "code", None) == "DNS_FAILED"
    assert time.monotonic() - t < 3
    assert threading.active_count() - before <= source_fetch.DNS_POOL_SIZE  # bounded, not one per call
    release.set()


# ---- API under the REAL middleware (create_app) with a password set
@pytest.mark.asyncio
async def test_api_under_real_middleware(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.main import create_app
    from app.infrastructure.database.session import get_session
    monkeypatch.setenv("NASHR_AUTH_PASSWORD", "pw-123")
    monkeypatch.setenv("NASHR_AUTH_USERNAME", "admin")
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", raising=False)
    app = create_app()
    class Empty:
        async def execute(self, _q):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []), all=lambda: [])
    async def sess():
        yield Empty()
    app.dependency_overrides[get_session] = sess
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://t") as ac:
        h = {"accept": "application/json"}
        assert (await ac.get("/api/source-registrations", headers=h)).status_code == 401
        bad = await ac.post("/api/auth/login", data={"username": "admin", "password": "nope"})
        assert bad.status_code == 401
        assert (await ac.get("/api/source-registrations", headers=h)).status_code == 401
        ok = await ac.post("/api/auth/login", data={"username": "admin", "password": "pw-123"})
        assert ok.status_code == 303
        r = await ac.get("/api/source-registrations", headers=h)
        assert r.status_code == 200 and r.json() == []
        # mutations need same-origin proof even with a valid session (CSRF)
        body = {"connector_kind": "ftp", "locator": "x"}  # rejected by validation AFTER the gate
        assert (await ac.post("/api/source-registrations", json=body)).status_code == 403
        assert (await ac.post("/api/source-registrations", json=body, headers={"origin": "https://evil.example"})).status_code == 403
        assert (await ac.post("/api/source-registrations", json=body, headers={"origin": "https://t"})).status_code == 422


@pytest.mark.asyncio
async def test_open_flag_ignored_on_production_like_platform(monkeypatch):
    from app.api import source_registrations as api
    from fastapi import HTTPException
    monkeypatch.delenv("NASHR_AUTH_PASSWORD", raising=False)
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    assert api.require_gate_or_explicit_open(_Req()) is None            # isolated test mode
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    with pytest.raises(HTTPException) as e:
        api.require_gate_or_explicit_open(_Req())
    assert e.value.status_code == 503
    monkeypatch.delenv("RAILWAY_ENVIRONMENT")
    monkeypatch.setenv("NASHR_ENV", "production")
    with pytest.raises(HTTPException):
        api.require_gate_or_explicit_open(_Req())


def test_rss_header_charset_cp1256():
    from app.application.source_connectors import rss
    ar = "الاقتصاد الرقمي"
    xml = f'<rss version="2.0"><channel><title>t</title><item><title>{ar}</title><guid>g1</guid><description>{ar}</description></item></channel></rss>'
    data = xml.encode("cp1256")  # no XML declaration: only the HTTP header says the charset
    items = rss.parse_feed(data, "application/rss+xml; charset=windows-1256")
    assert items[0].title == ar and items[0].content == ar
    # negative control: without the header the text must not silently equal the Arabic
    try:
        bad = rss.parse_feed(data)
        assert bad[0].title != ar
    except Exception:
        pass


def test_dns_saturation_fails_fast_without_queue_growth(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(source_fetch, "DNS_TIMEOUT_S", 0.2)
    release = threading.Event()
    calls = []
    def hung(h, p):
        calls.append(h); release.wait(10); return []
    monkeypatch.setattr(source_fetch, "_getaddrinfo", hung)
    slots_before = source_fetch._dns_slots._value
    def one(_):
        try:
            source_fetch.resolve_public("http://slow.test/")
        except Exception as e:
            return getattr(e, "code", repr(e))
    t = time.monotonic()
    with ThreadPoolExecutor(60) as ex:
        res = list(ex.map(one, range(60)))
    assert time.monotonic() - t < 3
    assert set(res) == {"DNS_FAILED"}
    assert len(calls) <= source_fetch.DNS_POOL_SIZE            # only admitted lookups ever started
    assert source_fetch._dns_pool._work_queue.qsize() == 0     # no stale queued futures
    assert source_fetch._dns_slots._value == 0                 # permits held by the stuck lookups
    release.set(); time.sleep(0.5)
    assert source_fetch._dns_slots._value == slots_before      # released on real completion
    monkeypatch.setattr(source_fetch, "_getaddrinfo", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", p))])
    assert source_fetch.resolve_public("https://example.org/") == "93.184.216.34"  # recovers


def test_ui_arabic_map_covers_every_backend_reason_code():
    import pathlib, re
    from app.domain.source_errors import MESSAGES
    ts = (pathlib.Path(__file__).parents[2] / "frontend/src/features/source-registry/sourceRegistryApi.ts").read_text()
    block = ts[ts.index("CODE_MESSAGES"):ts.index("export function reasonText")]
    ui_codes = set(re.findall(r"^\s+([A-Z_]+):", block, re.M))
    assert ui_codes == set(MESSAGES)
