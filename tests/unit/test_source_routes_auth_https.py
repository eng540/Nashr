"""Auth-on journey for the source routes through the REAL app (create_app, real middleware, real login), HTTPS base URL.
SQLite behind a small async shim; no network. Proves: gate, cookie flags, CSRF origin proof, tamper/expiry, fail-closed."""
import threading
import time

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from app.infrastructure.database.session import get_session
from app.main import create_app

BASE = "https://nashr.example"
PW = "correct horse battery staple"


class _Shim:
    def __init__(self, eng, lock): self.s, self.l = Session(eng), lock
    async def execute(self, stmt):
        with self.l: return self.s.execute(stmt)
    async def get(self, m, pk):
        with self.l: return self.s.get(m, pk)
    def add(self, o): self.s.add(o)
    async def commit(self):
        with self.l: self.s.commit()
    async def rollback(self):
        with self.l: self.s.rollback()
    async def refresh(self, o):
        with self.l: self.s.refresh(o)


def _app(monkeypatch, auth: bool, allow_open: bool = False, railway_domain: str | None = None):
    for k in ("NASHR_AUTH_PASSWORD", "NASHR_SOURCE_INGEST_ALLOW_OPEN", "RAILWAY_PUBLIC_DOMAIN", "RAILWAY_ENVIRONMENT", "NASHR_ENV"):
        monkeypatch.delenv(k, raising=False)
    if auth: monkeypatch.setenv("NASHR_AUTH_PASSWORD", PW)
    if allow_open: monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    if railway_domain: monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", railway_domain)
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SourceRegistrationModel.__table__.create(eng); SourceItemModel.__table__.create(eng)
    lock = threading.Lock()
    async def override():
        s = _Shim(eng, lock)
        try: yield s
        finally: s.s.close()
    app = create_app(); app.dependency_overrides[get_session] = override
    return app


def _client(app, **kw):
    return AsyncClient(transport=ASGITransport(app=app), base_url=BASE, **kw)


ROUTES = [("GET", "/api/source-registrations"), ("GET", "/api/source-registrations/candidates"),
          ("POST", "/api/source-registrations"), ("POST", "/api/source-registrations/x/sync"), ("POST", "/api/source-registrations/x/upload")]


@pytest.mark.asyncio
async def test_unauthenticated_every_source_route_is_401_and_browser_goes_to_login(monkeypatch):
    app = _app(monkeypatch, auth=True)
    async with _client(app) as c:
        for m, p in ROUTES:
            r = await c.request(m, p, json={} if m == "POST" else None, headers={"origin": BASE})
            assert r.status_code == 401, (m, p, r.status_code)
        r = await c.get("/source-registry", headers={"accept": "text/html"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


@pytest.mark.asyncio
async def test_login_cookie_flags_and_full_journey(monkeypatch):
    app = _app(monkeypatch, auth=True)
    async with _client(app) as c:
        bad = await c.post("/api/auth/login", data={"username": "admin", "password": "nope"})
        assert bad.status_code == 401 and "set-cookie" not in bad.headers
        ok = await c.post("/api/auth/login", data={"username": "admin", "password": PW}, follow_redirects=False)
        assert ok.status_code == 303
        sc = ok.headers["set-cookie"].lower()
        assert "httponly" in sc and "secure" in sc and "samesite=lax" in sc and "path=/" in sc and "max-age=" in sc
        assert PW.lower() not in sc
        # cookie is Secure: httpx only replays it over https, which is the point of the https base url
        r = await c.get("/api/source-registrations"); assert r.status_code == 200 and r.json() == []
        # mutation without same-origin proof is refused even with a valid session
        r = await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "a", "display_name": "a"})
        assert r.status_code == 403
        r = await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "a", "display_name": "a"}, headers={"origin": "https://evil.example"})
        assert r.status_code == 403
        r = await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "a", "display_name": "a"}, headers={"origin": BASE, "sec-fetch-site": "cross-site"})
        assert r.status_code == 403
        r = await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "a", "display_name": "a"}, headers={"origin": BASE})
        assert r.status_code == 201
        rid = r.json()["id"]
        up = await c.post(f"/api/source-registrations/{rid}/upload", files={"file": ("a.txt", "نص عربي للتجربة".encode(), "text/plain")}, headers={"origin": BASE})
        assert up.status_code == 200
        # logout removes access
        await c.post("/api/auth/logout", headers={"origin": BASE})
        c.cookies.clear()
        assert (await c.get("/api/source-registrations")).status_code == 401


@pytest.mark.asyncio
async def test_tampered_and_expired_tokens_rejected(monkeypatch):
    app = _app(monkeypatch, auth=True)
    from app.api import auth
    good = auth.issue_token("admin")
    payload, sig = good.rsplit(".", 1)
    expired_payload = __import__("base64").urlsafe_b64encode(b'{"u":"admin","exp":%d}' % (int(time.time()) - 5)).decode()
    cases = {"tampered-sig": f"{payload}.{'0' * 64}", "tampered-payload": f"{payload[:-2]}AA.{sig}",
             "expired": f"{expired_payload}.{auth._sign(expired_payload)}", "garbage": "x", "empty": ""}
    for name, tok in cases.items():
        async with _client(app, cookies={"nashr_session": tok}) as c:
            assert (await c.get("/api/source-registrations")).status_code == 401, name


@pytest.mark.asyncio
async def test_open_flag_does_not_bypass_auth_when_password_set(monkeypatch):
    app = _app(monkeypatch, auth=True, allow_open=True)
    async with _client(app) as c:
        assert (await c.get("/api/source-registrations")).status_code == 401


@pytest.mark.asyncio
async def test_fail_closed_without_password_and_production_ignores_open_flag(monkeypatch):
    app = _app(monkeypatch, auth=False)
    async with _client(app) as c:
        assert (await c.get("/api/source-registrations")).status_code == 503
    app = _app(monkeypatch, auth=False, allow_open=True)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    async with _client(app) as c:
        assert (await c.get("/api/source-registrations")).status_code == 503


@pytest.mark.asyncio
async def test_tls_terminated_proxy_origin_needs_public_domain(monkeypatch):
    """Behind Railway the ASGI app sees http://host. A browser Origin of https://host is only accepted when
    RAILWAY_PUBLIC_DOMAIN names that host. Records the deployment dependency instead of hiding it."""
    from app.api import auth
    for domain, expected in ((None, 403), ("nashr.example", 201)):
        app = _app(monkeypatch, auth=True, railway_domain=domain)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://nashr.example") as c:
            c.cookies.set("nashr_session", auth.issue_token("admin"), domain="nashr.example")
            r = await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "a", "display_name": "a"}, headers={"origin": "https://nashr.example"})
            assert r.status_code == expected, (domain, r.status_code, r.text)
