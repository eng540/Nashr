"""Routes for stored units through the REAL app (create_app). SQLite + shim. Auth gate checked too."""
import hashlib
import threading
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel, SourceUnitModel, SourceUnitRelationModel
from app.infrastructure.database.session import get_session
from app.main import create_app

BASE = "https://nashr.example"
TXT = {"a": "الطاقة الشمسية تنمو بسرعة في المنطقة.", "a2": "الكلفة تنخفض كل عام بشكل واضح.", "b": "لا تنمو الطاقة الشمسية بسرعة في الشتاء."}


class Shim:
    def __init__(self, eng, lock): self.s, self.l = Session(eng), lock
    async def execute(self, q):
        with self.l: return self.s.execute(q)
    async def get(self, m, pk):
        with self.l: return self.s.get(m, pk)
    def add(self, o): self.s.add(o)
    async def commit(self):
        with self.l: self.s.commit()
    async def rollback(self):
        with self.l: self.s.rollback()
    async def refresh(self, o):
        with self.l: self.s.refresh(o)


def build(monkeypatch, auth=False):
    for k in ("NASHR_AUTH_PASSWORD", "NASHR_SOURCE_INGEST_ALLOW_OPEN", "RAILWAY_ENVIRONMENT", "NASHR_ENV"): monkeypatch.delenv(k, raising=False)
    if auth: monkeypatch.setenv("NASHR_AUTH_PASSWORD", "pw")
    else: monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for m in (SourceRegistrationModel, SourceItemModel, SourceUnitModel, SourceUnitRelationModel): m.__table__.create(eng)
    lock = threading.Lock()
    ids = {}
    with Session(eng) as s:
        for rk in ("a", "b"):
            r = SourceRegistrationModel(id=uuid4(), connector_kind="text", locator=rk, display_name=rk); s.add(r); s.flush(); ids["r_" + rk] = r.id
        for k, body in TXT.items():
            it = SourceItemModel(id=uuid4(), registration_id=ids["r_b" if k == "b" else "r_a"], external_id=k, title=k, content=body,
                                 content_sha256=hashlib.sha256(body.encode()).hexdigest(), mime_type="text/plain")
            s.add(it); ids["i_" + k] = it.id
        s.commit()
    async def override():
        s = Shim(eng, lock)
        try: yield s
        finally: s.s.close()
    app = create_app(); app.dependency_overrides[get_session] = override
    return app, ids, eng


def client(app, **kw): return AsyncClient(transport=ASGITransport(app=app), base_url=BASE, **kw)
H = {"origin": BASE}


@pytest.mark.asyncio
async def test_create_get_relate_and_compose_over_http(monkeypatch):
    app, ix, eng = build(monkeypatch)
    async with client(app) as c:
        async def mk(item, t, a, b):
            r = await c.post("/api/source-units", json={"item_id": str(ix[item]), "unit_type": t, "span_start": a, "span_end": b}, headers=H)
            assert r.status_code == 201, r.text
            return r.json()
        u1, u2, u3 = await mk("i_a", "fact", 0, len(TXT["a"])), await mk("i_a2", "evidence", 0, len(TXT["a2"])), await mk("i_b", "argument", 0, len(TXT["b"]))
        assert u1["text"] == TXT["a"] and u1["reference"]["state"] == "ok" and u1["reference"]["title"] == "a" and u1["reference"]["external_id"] == "a"
        rel = await c.post("/api/source-units/relations", json={"from_unit_id": u1["id"], "to_unit_id": u3["id"], "kind": "contradicts"}, headers=H)
        assert rel.status_code == 201 and rel.json()["cross_source"] is True
        got = (await c.get(f"/api/source-units/{u1['id']}")).json()
        assert got["relations"] == [{"id": rel.json()["id"], "kind": "contradicts", "direction": "out", "other_unit_id": u3["id"], "cross_source": True}]
        assert (await c.get(f"/api/source-units/{u3['id']}")).json()["relations"][0]["direction"] == "in"
        r = await c.get("/api/source-units/compose", params=[("ids", u["id"]) for u in (u1, u2, u3)])
        d = r.json()
        assert r.status_code == 200 and d["mode"] == "extractive" and d["source_count"] == 2 and d["unit_count"] == 3
        assert d["answer"] == f"{TXT['a']} [1] {TXT['a2']} [2] {TXT['b']} [3]"
        assert [p["reference"]["external_id"] for p in d["pieces"]] == ["a", "a2", "b"]


@pytest.mark.asyncio
async def test_compose_refusals_and_errors_are_arabic_codes(monkeypatch):
    app, ix, eng = build(monkeypatch)
    async with client(app) as c:
        ids = []
        for item in ("i_a", "i_a2", "i_b"):
            ids.append((await c.post("/api/source-units", json={"item_id": str(ix[item]), "unit_type": "fact", "span_start": 0, "span_end": 8}, headers=H)).json()["id"])
        q = lambda xs: [("ids", x) for x in xs]
        r = await c.get("/api/source-units/compose", params=q(ids[:2])); assert r.status_code == 422 and r.json()["detail"]["code"] == "COMPOSE_NEEDS_THREE_UNITS"
        r = await c.get("/api/source-units/compose", params=q([ids[0], ids[0], ids[1]])); assert r.json()["detail"]["code"] == "COMPOSE_NEEDS_THREE_UNITS"   # duplicates do not count
        # three units but one registration only
        extra = (await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "quote", "span_start": 0, "span_end": 8}, headers=H)).json()["id"]
        r = await c.get("/api/source-units/compose", params=q([ids[0], ids[1], extra])); assert r.json()["detail"]["code"] == "COMPOSE_NEEDS_TWO_SOURCES"
        # a source change makes composition refuse instead of citing stale text
        with Session(eng) as s:
            it = s.get(SourceItemModel, ix["i_b"]); it.content = "نص مختلف تماما"; it.content_sha256 = "0" * 64; s.commit()
        r = await c.get("/api/source-units/compose", params=q(ids)); assert r.status_code == 409 and r.json()["detail"]["code"] == "COMPOSE_STALE_REFERENCE"
        assert "مرجع" in r.json()["detail"]["message"]
        r = await c.get("/api/source-units/compose", params=q(ids + [str(uuid4())])); assert r.status_code == 409   # units are checked in order: the stale one is hit before the unknown id
        r = await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "zzz", "span_start": 0, "span_end": 3}, headers=H); assert r.status_code == 422 and r.json()["detail"]["code"] == "UNIT_TYPE_UNKNOWN"
        r = await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 0, "span_end": 8}, headers=H); assert r.status_code == 409
        assert (await c.get(f"/api/source-units/{uuid4()}")).status_code == 404
        r = await c.get("/api/source-units/compose", params=q([ids[0], ids[1], str(uuid4())])); assert r.status_code == 404 and r.json()["detail"]["code"] == "UNIT_NOT_FOUND"
        assert (await c.get("/api/source-units/compose", params=q(["not-a-uuid"] * 3))).status_code == 422
        r = await c.get("/api/source-units/compose", params=q([str(uuid4()) for _ in range(13)])); assert r.status_code == 422


@pytest.mark.asyncio
async def test_unit_routes_are_gated(monkeypatch):
    app, ix, eng = build(monkeypatch, auth=True)
    async with client(app) as c:
        for m, p in (("GET", f"/api/source-units/{uuid4()}"), ("GET", "/api/source-units/compose"), ("POST", "/api/source-units"), ("POST", "/api/source-units/relations")):
            assert (await c.request(m, p, json={} if m == "POST" else None, headers=H)).status_code == 401, (m, p)
    app, ix, eng = build(monkeypatch)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN")
    async with client(app) as c:      # no password, no open flag: fail closed
        assert (await c.get(f"/api/source-units/{uuid4()}")).status_code == 503
        assert (await c.post("/api/source-units", json={"item_id": str(uuid4()), "unit_type": "fact", "span_start": 0, "span_end": 1}, headers=H)).status_code == 503
    app, ix, eng = build(monkeypatch, auth=True)
    from app.api import auth
    async with client(app, cookies={"nashr_session": auth.issue_token("admin")}) as c:   # session but no Origin: mutation refused
        r = await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 0, "span_end": 3})
        assert r.status_code == 403
        assert (await c.get(f"/api/source-units/{uuid4()}")).status_code == 404


@pytest.mark.asyncio
async def test_file_registration_is_one_document_identity_new_upload_replaces_content_and_stales_units(monkeypatch):
    """Existing behavior, pinned (not changed): for file kinds the item identity is the registration locator, the uploaded
    filename is ignored. A second upload under another filename is a new VERSION of the same document (UPDATED), not a second
    item, and units saved on the old text report source_changed instead of silently following."""
    app, ix, eng = build(monkeypatch)
    async with client(app) as c:
        reg = (await c.post("/api/source-registrations", json={"connector_kind": "text", "locator": "doc-1", "display_name": "d"}, headers=H)).json()
        up = lambda name, body: c.post(f"/api/source-registrations/{reg['id']}/upload", files={"file": (name, body.encode(), "text/plain")}, headers=H)
        r1 = await up("first.txt", "النص الأول للوثيقة الاولى هنا"); assert r1.status_code == 200 and r1.json()["counts"]["NEW"] == 1
        with Session(eng) as s:
            from sqlalchemy import select
            item_id = s.execute(select(SourceItemModel.id).where(SourceItemModel.external_id.like("%doc-1%"))).scalar()
        assert item_id is not None
        u = await c.post("/api/source-units", json={"item_id": str(item_id), "unit_type": "fact", "span_start": 0, "span_end": 10}, headers=H); assert u.status_code == 201
        r2 = await up("completely-different-name.txt", "نص مختلف تماما للوثيقة نفسها بعد التحديث"); assert r2.status_code == 200
        assert r2.json()["counts"]["UPDATED"] == 1 and r2.json()["counts"]["NEW"] == 0
        with Session(eng) as s:
            rows = s.execute(select(SourceItemModel).where(SourceItemModel.external_id.like("%doc-1%"))).scalars().all()
            assert len(rows) == 1 and rows[0].id == item_id and rows[0].content.startswith("نص مختلف")
        got = (await c.get(f"/api/source-units/{u.json()['id']}")).json()
        assert got["reference"]["state"] == "source_changed" and got["text"].startswith("النص الأول")      # old text kept, flagged
        r3 = await up("x.txt", "نص مختلف تماما للوثيقة نفسها بعد التحديث"); assert r3.json()["counts"]["UNCHANGED"] == 1


@pytest.mark.asyncio
async def test_list_and_open_source_ok_changed_missing_and_bounds(monkeypatch):
    app, ix, eng = build(monkeypatch)
    long_a = "ا" * 1000 + "الطاقة الشمسية تنمو" + "ب" * 1000
    with Session(eng) as s:
        it = s.get(SourceItemModel, ix["i_a"]); it.content = long_a; it.content_sha256 = hashlib.sha256(long_a.encode()).hexdigest(); s.commit()
    async with client(app) as c:
        a0 = long_a.index("الطاقة"); a1 = a0 + len("الطاقة الشمسية تنمو")
        mk = lambda item, a, b: c.post("/api/source-units", json={"item_id": str(ix[item]), "unit_type": "fact", "span_start": a, "span_end": b}, headers=H)
        u1 = (await mk("i_a", a0, a1)).json(); u2 = (await mk("i_b", 0, len(TXT["b"]))).json()
        r = await c.get("/api/source-units"); d = r.json()
        assert r.status_code == 200 and len(d["units"]) == 2 and d["truncated"] is False
        by = {u["id"]: u for u in d["units"]}
        assert by[u1["id"]]["state"] == "ok" and by[u1["id"]]["source_name"] == "a" and by[u1["id"]]["unit_type"] == "fact"
        assert (await c.get("/api/source-units", params={"limit": 1})).json()["truncated"] is True
        assert (await c.get("/api/source-units", params={"limit": 0})).status_code == 422 and (await c.get("/api/source-units", params={"limit": 101})).status_code == 422
        o = (await c.get(f"/api/source-units/{u1['id']}/source")).json()
        assert o["state"] == "ok" and o["context"]["span"] == "الطاقة الشمسية تنمو" and o["source_name"] == "a" and o["connector_kind"] == "text"
        assert len(o["context"]["before"]) == 400 and len(o["context"]["after"]) == 400 and o["context"]["truncated_before"] and o["context"]["truncated_after"]
        assert o["context"]["before"] + o["context"]["span"] + o["context"]["after"] == long_a[a0 - 400:a1 + 400]
        o2 = (await c.get(f"/api/source-units/{u2['id']}/source")).json()
        assert o2["context"]["truncated_before"] is False and o2["context"]["before"] == "" and o2["context"]["truncated_after"] is False
        with Session(eng) as s:   # source changes: reported, never followed
            it = s.get(SourceItemModel, ix["i_b"]); it.content = "نص جديد تماما لا يطابق"; it.content_sha256 = "1" * 64; s.commit()
        o3 = (await c.get(f"/api/source-units/{u2['id']}/source")).json()
        assert o3["state"] == "source_changed" and o3["context"] is None and o3["saved_text"] == TXT["b"]
        assert "نص جديد" not in str(o3)
        assert (await c.get(f"/api/source-units/{uuid4()}/source")).status_code == 404
        assert (await c.get("/api/source-units/not-a-uuid/source")).status_code == 422


@pytest.mark.asyncio
async def test_list_and_open_source_gated(monkeypatch):
    app, ix, eng = build(monkeypatch, auth=True)
    async with client(app) as c:
        assert (await c.get("/api/source-units")).status_code == 401
        assert (await c.get(f"/api/source-units/{uuid4()}/source")).status_code == 401
    app, ix, eng = build(monkeypatch)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN")
    async with client(app) as c:
        assert (await c.get("/api/source-units")).status_code == 503


@pytest.mark.asyncio
async def test_item_list_content_window_and_expected_sha_guard(monkeypatch):
    app, ix, eng = build(monkeypatch)
    text = "😀" + "س" * 9000 + "ختام"          # an astral char first: offsets are code points, not UTF-16 units
    with Session(eng) as s:
        it = s.get(SourceItemModel, ix["i_a"]); it.content = text; it.content_sha256 = hashlib.sha256(text.encode()).hexdigest(); s.commit()
        sha = it.content_sha256
    async with client(app) as c:
        r = await c.get("/api/source-items", params={"registration_id": str(ix["r_a"])}); d = r.json()
        assert r.status_code == 200 and d["truncated"] is False and {i["external_id"] for i in d["items"]} == {"a", "a2"}
        assert next(i for i in d["items"] if i["external_id"] == "a")["length"] == len(text)
        assert (await c.get("/api/source-items", params={"registration_id": str(uuid4())})).json()["items"] == []
        assert (await c.get("/api/source-items", params={"registration_id": str(ix["r_a"]), "limit": 1})).json()["truncated"] is True
        assert (await c.get("/api/source-items")).status_code == 422
        w = (await c.get(f"/api/source-items/{ix['i_a']}/content", params={"offset": 0, "limit": 4000})).json()
        assert w["text"] == text[:4000] and w["text"][0] == "😀" and w["total"] == len(text) and w["has_more"] and not w["has_previous"] and w["content_sha256"] == sha
        w2 = (await c.get(f"/api/source-items/{ix['i_a']}/content", params={"offset": 8000, "limit": 8000})).json()
        assert w2["text"] == text[8000:] and w2["has_more"] is False and w2["has_previous"] is True
        assert (await c.get(f"/api/source-items/{ix['i_a']}/content", params={"offset": 10**9})).json()["text"] == ""
        for bad in ({"limit": 8001}, {"limit": 0}, {"offset": -1}):
            assert (await c.get(f"/api/source-items/{ix['i_a']}/content", params=bad)).status_code == 422
        assert (await c.get(f"/api/source-items/{uuid4()}/content")).status_code == 404
        # span chosen on the window maps to the same text server-side (code points)
        ok = await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 0, "span_end": 3, "expected_sha256": sha}, headers=H)
        assert ok.status_code == 201 and ok.json()["text"] == "😀سس"
        bad = await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 5, "span_end": 9, "expected_sha256": "0" * 64}, headers=H)
        assert bad.status_code == 409 and bad.json()["detail"]["code"] == "SOURCE_CHANGED_SINCE_VIEW" and "تغيّر" in bad.json()["detail"]["message"]
        assert (await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": 5, "span_end": 9, "expected_sha256": "short"}, headers=H)).status_code == 422


@pytest.mark.asyncio
async def test_item_routes_gated(monkeypatch):
    app, ix, eng = build(monkeypatch, auth=True)
    async with client(app) as c:
        assert (await c.get("/api/source-items", params={"registration_id": str(ix["r_a"])})).status_code == 401
        assert (await c.get(f"/api/source-items/{ix['i_a']}/content")).status_code == 401
    app, ix, eng = build(monkeypatch)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN")
    async with client(app) as c:
        assert (await c.get(f"/api/source-items/{ix['i_a']}/content")).status_code == 503


@pytest.mark.asyncio
async def test_list_is_newest_first_three_queries_and_text_capped(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import event
    app, ix, eng = build(monkeypatch)
    big = "ن" * 3000
    with Session(eng) as s:
        it = s.get(SourceItemModel, ix["i_a"]); it.content = big; it.content_sha256 = hashlib.sha256(big.encode()).hexdigest(); s.commit()
    async with client(app) as c:
        ids = []
        for k, (a, b) in enumerate([(0, 10), (10, 20), (20, 3000)]):
            ids.append((await c.post("/api/source-units", json={"item_id": str(ix["i_a"]), "unit_type": "fact", "span_start": a, "span_end": b}, headers=H)).json()["id"])
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with Session(eng) as s:   # explicit, distinct timestamps: ids[1] newest, ids[0] oldest
            for uid, days in ((ids[0], 0), (ids[2], 1), (ids[1], 2)):
                s.get(SourceUnitModel, __import__("uuid").UUID(uid)).created_at = base + timedelta(days=days)
            s.commit()
        stmts = []
        event.listen(eng, "before_cursor_execute", lambda *a: stmts.append(a[2]))
        d = (await c.get("/api/source-units")).json()
        assert [u["id"] for u in d["units"]] == [ids[1], ids[2], ids[0]]
        assert len([x for x in stmts if x.lstrip().upper().startswith("SELECT")]) == 3
        long = next(u for u in d["units"] if u["id"] == ids[2])
        assert len(long["text"]) == 600 and long["text_truncated"] is True
        assert next(u for u in d["units"] if u["id"] == ids[0])["text_truncated"] is False
        assert (await c.get("/api/source-units", params={"limit": 2})).json()["truncated"] is True
