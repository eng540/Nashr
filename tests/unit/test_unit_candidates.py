"""Stored source items (real SQLite rows) -> units -> review-only typed candidates.
Candidates are heuristic and unlabeled; these tests prove plumbing, provenance, gating and
that classify_pair semantics are unchanged. They are NOT quality evidence."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.domain.knowledge_model import classify_pair, similarity
from app.domain.unit_candidates import MAX_UNITS, _polarity, StoredItem, build_units, find_candidates
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from tests.unit.test_source_model_constraints import _SyncAsAsync

DUP = "الخرسانة المسلحة تحتاج معالجة بالماء لمدة سبعة ايام بعد الصب"
NEG = "الخرسانة المسلحة لا تحتاج ابدا معالجة بالماء لمدة سبعة ايام بعد الصب"
NEG_SHORT = "الخرسانة المسلحة لا تحتاج معالجة بالماء لمدة سبعة ايام بعد الصب"
REL_A = "محكمة التمييز الاردنية تصدق على حكم الاعدام بحق منفذي هجوم كنيسة حمود"
REL_B = "الاردن حكم نهائي بالاعدام لمنفذي هجوم كنيسة حمود صادقت محكمة التمييز عليه"
UNREL = "اسعار النفط ترتفع قليلا في تعاملات اليوم مع توقعات بزيادة الطلب"


def _seed(eng):
    ids = {}
    with Session(eng) as s:
        for name, active in (("r1", True), ("r2", True), ("off", False)):
            r = SourceRegistrationModel(id=uuid4(), connector_kind="rss", locator=f"https://e.org/{name}",
                                        display_name=name, active=active)
            s.add(r); ids[name] = r.id
        s.flush()

        def item(reg, ext, content, missing=False):
            i = SourceItemModel(id=uuid4(), registration_id=ids[reg], external_id=ext, title="t", content=content,
                                content_sha256="sha-" + ext, mime_type="text/plain", missing_upstream=missing,
                                updated_at=datetime.now(timezone.utc))
            s.add(i); ids[ext] = i.id
        item("r1", "a", f"{DUP}. {UNREL}.")
        item("r2", "b", f"{DUP}. {REL_A}.")           # duplicate of a's first sentence + related with c
        item("r2", "c", f"{NEG}. {REL_B}.")           # contradicts a/b's first sentence, related to b's second
        item("r1", "gone", DUP, missing=True)          # missing upstream: must be skipped
        item("off", "hidden", DUP)                     # inactive registration: must be excluded
        s.commit()
    return ids


@pytest.fixture
def seeded(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    SourceRegistrationModel.__table__.create(eng)
    SourceItemModel.__table__.create(eng)
    return eng, _seed(eng)


async def _client(eng, monkeypatch, open_=True):
    from app.api import source_registrations as api
    from app.infrastructure.database.session import get_session
    if open_:
        monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    s = Session(eng)
    app = FastAPI(); app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: _SyncAsAsync(s)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t"), s


@pytest.mark.asyncio
async def test_store_to_unit_to_candidate_with_real_rows_and_provenance(seeded, monkeypatch):
    eng, ids = seeded
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        r = await ac.get("/api/source-registrations/candidates")
    s.close()
    assert r.status_code == 200
    body = r.json()
    assert body["heuristic_version"] == "unit-candidates-v1" and body["truncated"] is False
    kinds = {}
    for c in body["candidates"]:
        assert c["review_only"] is True
        items = {e["item_id"] for e in c["evidence"]}
        assert len(items) == 2                        # cross-item only
        assert str(ids["gone"]) not in items and str(ids["hidden"]) not in items
        for e in c["evidence"]:                       # provenance traces to the real row
            assert e["content_sha256"] == "sha-" + next(k for k in ("a", "b", "c") if str(ids[k]) == e["item_id"])
            assert e["registration_id"] in {str(ids["r1"]), str(ids["r2"])}
        kinds.setdefault(c["kind"], []).append(c)
    assert "duplicates" in kinds and "contradicts" in kinds and "possibly_related" in kinds
    assert all(c["similarity"] >= 0.9 for c in kinds["duplicates"])
    assert all(c["similarity"] < 0.9 for c in kinds["possibly_related"])


@pytest.mark.asyncio
async def test_inactive_missing_and_registration_filter(seeded, monkeypatch):
    eng, ids = seeded
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        r = await ac.get(f"/api/source-registrations/candidates?registration_id={ids['r1']}")
        bad = await ac.get("/api/source-registrations/candidates?related_threshold=0.1")
    s.close()
    assert r.json()["candidates"] == []               # one registration alone has no cross-item pair here
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_candidates_route_is_gated(monkeypatch):
    from app.api import source_registrations as api
    from app.infrastructure.database.session import get_session
    monkeypatch.delenv("NASHR_AUTH_PASSWORD", raising=False)
    monkeypatch.delenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", raising=False)
    app = FastAPI(); app.include_router(api.router)

    async def none():
        yield None
    app.dependency_overrides[get_session] = none
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        assert (await ac.get("/api/source-registrations/candidates")).status_code == 503
        monkeypatch.setenv("NASHR_AUTH_PASSWORD", "pw")
        assert (await ac.get("/api/source-registrations/candidates")).status_code == 401  # no session cookie
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    monkeypatch.delenv("NASHR_AUTH_PASSWORD")
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        assert (await ac.get("/api/source-registrations/candidates")).status_code == 503  # open flag ignored in prod


def test_classify_semantics_unchanged_and_related_tier_is_separate():
    texts = [DUP, NEG, REL_A, REL_B, UNREL, DUP + " كلمة"]
    items = [StoredItem(f"i{n}", "r", t, "h") for n, t in enumerate(texts)]
    units, prov = build_units(items)
    res = find_candidates(units, prov)
    by_pair = {(c["evidence"][0]["unit_id"], c["evidence"][1]["unit_id"]): c["kind"] for c in res["candidates"]}
    for i, a in enumerate(units):
        for b in units[i + 1:]:
            expected = classify_pair(a.text, b.text)
            got = by_pair.get((a.id, b.id)) or by_pair.get((b.id, a.id))
            if expected == "duplicates" and _polarity(a.text) != _polarity(b.text):
                assert got == "polarity_conflict"
            elif expected:
                assert got == expected
            else:
                assert got in (None, "possibly_related")
                if got:
                    assert similarity(a.text, b.text) >= 0.3
    assert any(k == "possibly_related" for k in by_pair.values())


def test_build_units_rules_and_determinism():
    it = [StoredItem("z", "r", "كيف احسب كمية حديد التسليح للسقف؟ قصير. " + DUP, "h"),
          StoredItem("m", "r", DUP, "h", missing_upstream=True)]
    u1, _ = build_units(it); u2, _ = build_units(list(reversed(it)))
    assert [x.id for x in u1] == [x.id for x in u2] == ["z:0", "z:1"]
    assert [x.kind for x in u1] == ["question", "statement"]   # never labelled 'fact'


def test_unit_cap_is_reported():
    items = [StoredItem(f"i{n:04d}", "r", f"جملة رقم {n} تحتاج الى مراجعة بشرية قبل اي استخدام", "h") for n in range(MAX_UNITS + 5)]
    units, prov = build_units(items)
    res = find_candidates(units, prov)
    assert res["truncated"] is True and res["limits"]["units_capped"] and res["unit_count"] == MAX_UNITS


def _kind(a, b, **kw):
    units, prov = build_units([StoredItem("p", "r", a, "h"), StoredItem("q", "r", b, "h")])
    return [c["kind"] for c in find_candidates(units, prov, **kw)["candidates"]]


def test_classify_pair_still_calls_single_negation_word_a_duplicate_but_candidates_quarantine_it():
    """Synthetic. classify_pair is unchanged: one inserted 'لا' in 11 words gives Jaccard 0.917 and the
    >=0.9 duplicate rule runs first. The candidate layer reports it as polarity_conflict instead."""
    assert classify_pair(DUP, NEG_SHORT) == "duplicates"
    assert _kind(DUP, NEG_SHORT) == ["polarity_conflict"]


def test_polarity_quarantine_does_not_create_new_false_conflicts():
    assert _kind(DUP, DUP + " قليلا") == ["duplicates"]                 # "قليلا" contains "لا" but is not negation
    assert _kind(DUP, DUP.replace("بعد", "الا بعد")) == ["duplicates"]  # "الا" (illa) is not a negation cue
    assert _kind(NEG_SHORT, NEG_SHORT + " جدا") == ["duplicates"]       # both negated: same polarity
    assert _kind(DUP, DUP) == ["duplicates"]
    assert _polarity("هذا ليس صحيحا") and _polarity("لم يحدث") and not _polarity("مثلا قليلا")


def test_polarity_cue_known_false_alarm_is_documented():
    """'غير' is also an ordinary adjective marker ('غير مباشر'): a near-identical pair that differs only
    by it is quarantined as polarity_conflict (review-only), a known false alarm of this heuristic."""
    a = "الاتصال المباشر بين الطرفين يتم عبر الوسيط المعتمد من الجهة المسؤولة"
    assert _kind(a, a.replace("الاتصال المباشر", "الاتصال غير المباشر")) == ["polarity_conflict"]


def test_cross_item_only_default_and_opt_in():
    units, prov = build_units([StoredItem("one", "r", f"{DUP}. {DUP} ايضا.", "h")])
    assert find_candidates(units, prov)["candidates"] == []                        # same item: skipped
    assert find_candidates(units, prov, cross_item_only=False)["candidates"] != []


def test_ui_labels_cover_every_candidate_kind_the_backend_can_emit():
    import pathlib
    import re
    src = (pathlib.Path(__file__).parents[2] / "frontend/src/features/source-registry/SourceRegistryPage.tsx").read_text()
    block = src[src.index("CANDIDATE_LABELS"):src.index("export function candidateLabel")]
    ui = set(re.findall(r"^\s+(\w+):", block, re.M))
    emitted = {"duplicates", "contradicts", "extends", "possibly_related", "polarity_conflict"}
    assert emitted <= ui
    import app.domain.unit_candidates as uc
    body = pathlib.Path(uc.__file__).read_text()
    for kind in re.findall(r'"(duplicates|contradicts|extends|possibly_related|polarity_conflict)"', body):
        assert kind in ui


def _bulk(eng, n_items, sentences_per_item, template):
    with Session(eng) as s:
        reg = SourceRegistrationModel(id=uuid4(), connector_kind="rss", locator="https://e.org/bulk", display_name="bulk", active=True)
        s.add(reg); s.flush()
        for n in range(n_items):
            body = ". ".join(template.format(n=f"{n}-{k}") for k in range(sentences_per_item)) + "."
            s.add(SourceItemModel(id=uuid4(), registration_id=reg.id, external_id=f"x{n}", title="t", content=body,
                                  content_sha256=f"h{n}", mime_type="text/plain", missing_upstream=False,
                                  updated_at=datetime.now(timezone.utc)))
        s.commit()


TEMPLATE = "نشرة اقتصادية يومية تتضمن اسعار العملات والاسهم والنفط في الاسواق الرئيسية رقم {n}"


@pytest.mark.asyncio
async def test_adversarial_templated_feed_through_real_route_is_bounded(tmp_path, monkeypatch):
    import time
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    SourceRegistrationModel.__table__.create(eng); SourceItemModel.__table__.create(eng)
    _bulk(eng, 200, 3, TEMPLATE)          # 600 near-identical units: 179,700 raw pairs
    ac, s = await _client(eng, monkeypatch)
    t0 = time.monotonic()
    async with ac:
        r = await ac.get("/api/source-registrations/candidates")
    elapsed = time.monotonic() - t0
    s.close()
    body = r.json()
    assert r.status_code == 200 and len(r.content) < 200_000          # was ~91 MB unbounded
    assert len(body["candidates"]) == 100 and body["truncated"] is True
    assert body["limits"]["candidates_capped"] and body["limits"]["pairs_capped"]
    assert body["coverage"]["pairs_examined"] == 60_000 and body["coverage"]["candidates_found"] > 100
    cov = body["coverage"]
    assert cov["units_used"] == 600 and cov["items_with_units"] == 200 and cov["items_compared"] <= 200
    assert cov["pairs_eligible"] == 600 * 599 // 2 - 200 * 3 and cov["pairs_examined"] < cov["pairs_eligible"]
    assert elapsed < 15
    sims = [c["similarity"] for c in body["candidates"]]
    assert sims == sorted(sims, reverse=True)


@pytest.mark.asyncio
async def test_item_query_limit_is_detected_and_reported(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    SourceRegistrationModel.__table__.create(eng); SourceItemModel.__table__.create(eng)
    _bulk(eng, 502, 1, "جملة مختلفة تماما عن الاخريات {n} " + "كلمة" * 3)
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        r = await ac.get("/api/source-registrations/candidates?max_candidates=5")
        over = await ac.get("/api/source-registrations/candidates?max_candidates=101")
    s.close()
    body = r.json()
    assert body["limits"]["items_capped"] is True and body["coverage"]["items_loaded"] == 500 and body["truncated"] is True
    assert len(body["candidates"]) <= 5
    assert over.status_code == 422


def test_core_caps_report_which_limit_bit():
    items = [StoredItem(f"i{n:03d}", "r", TEMPLATE.format(n=n), "h") for n in range(40)]
    units, prov = build_units(items)
    full = find_candidates(units, prov, max_candidates=1000)
    assert full["truncated"] is False and full["coverage"]["candidates_found"] == len(full["candidates"]) == 780
    cap = find_candidates(units, prov, max_candidates=10)
    assert len(cap["candidates"]) == 10 and cap["limits"]["candidates_capped"] and not cap["limits"]["pairs_capped"]
    pc = find_candidates(units, prov, max_pairs=50)
    assert pc["limits"]["pairs_capped"] and pc["coverage"]["pairs_examined"] == 50


@pytest.mark.asyncio
async def test_cpu_work_runs_off_the_event_loop_thread(seeded, monkeypatch):
    import threading
    seen = {}
    real = __import__("app.domain.unit_candidates", fromlist=["x"]).find_candidates

    def spy(*a, **k):
        seen["thread"] = threading.current_thread()
        return real(*a, **k)
    monkeypatch.setattr("app.domain.unit_candidates.find_candidates", spy)
    eng, _ = seeded
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        r = await ac.get("/api/source-registrations/candidates")
    s.close()
    assert r.status_code == 200 and seen["thread"] is not threading.main_thread()


@pytest.mark.asyncio
async def test_expensive_scans_are_not_queued_beyond_the_job_limit(seeded, monkeypatch):
    import asyncio
    import threading
    from app.api import source_registrations as api
    gate, started = threading.Event(), threading.Event()
    real = api.unit_candidates_mod.find_candidates

    def slow(*a, **k):
        started.set(); gate.wait(5)
        return real(*a, **k)
    monkeypatch.setattr(api.unit_candidates_mod, "find_candidates", slow)
    monkeypatch.setattr(api, "MAX_CANDIDATE_JOBS", 1)
    eng, _ = seeded
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        first = asyncio.create_task(ac.get("/api/source-registrations/candidates"))
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.02)
        second = await ac.get("/api/source-registrations/candidates")
        gate.set()
        r1 = await first
        third = await ac.get("/api/source-registrations/candidates")   # slot released afterwards
    s.close()
    assert second.status_code == 429 and r1.status_code == 200 and third.status_code == 200
    assert api._candidate_jobs == 0


def test_coverage_counts_are_about_examined_pairs_not_all_possible():
    items = [StoredItem(f"i{n:03d}", "r", TEMPLATE.format(n=n), "h") for n in range(30)]
    units, prov = build_units(items)
    r = find_candidates(units, prov, max_pairs=40)
    c = r["coverage"]
    assert c["pairs_eligible"] == 30 * 29 // 2 and c["pairs_examined"] == 40
    # 40 of 435 pairs already touch all 30 items (row 0 pairs unit 0 with everyone): an item count alone would
    # overstate coverage, which is why pairs_examined/pairs_eligible is the honest measure
    assert c["items_compared"] == c["items_with_units"] == 30 and c["pairs_examined"] < c["pairs_eligible"]
    assert c["candidates_found"] <= 40 and "only pairs actually examined" in c["note"]
    full = find_candidates(units, prov, max_pairs=10_000)
    assert full["coverage"]["pairs_examined"] == full["coverage"]["pairs_eligible"] and full["coverage"]["items_compared"] == 30


@pytest.mark.asyncio
async def test_slot_released_on_failure_and_held_by_orphaned_worker_until_it_finishes(seeded, monkeypatch):
    import asyncio
    import threading
    from app.api import source_registrations as api
    monkeypatch.setattr(api, "MAX_CANDIDATE_JOBS", 2)
    eng, _ = seeded
    real = api.unit_candidates_mod.find_candidates
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        monkeypatch.setattr(api.unit_candidates_mod, "find_candidates", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
        with pytest.raises(RuntimeError):
            await ac.get("/api/source-registrations/candidates")
        assert api._candidate_jobs == 0                        # failure releases the slot
        gate, running = threading.Event(), []
        def slow(*a, **k):
            running.append(1); gate.wait(10); return real(*a, **k)
        monkeypatch.setattr(api.unit_candidates_mod, "find_candidates", slow)
        tasks = [asyncio.create_task(ac.get("/api/source-registrations/candidates")) for _ in range(2)]
        for _ in range(150):
            if len(running) == 2:
                break
            await asyncio.sleep(0.02)
        assert len(running) == 2
        for t_ in tasks:
            t_.cancel()                                        # both requests are abandoned...
        for t_ in tasks:
            with pytest.raises(asyncio.CancelledError):
                await t_
        assert api._candidate_jobs == 2                        # ...but both CPU workers still run: slots stay held
        flood = await asyncio.gather(*[ac.get("/api/source-registrations/candidates") for _ in range(10)])
        assert [r.status_code for r in flood] == [429] * 10    # no new admission while orphans run
        assert len(running) == 2                               # and no extra worker was started
        gate.set()
        for _ in range(150):
            if api._candidate_jobs == 0:
                break
            await asyncio.sleep(0.02)
        assert api._candidate_jobs == 0                        # released only when the workers really finished
        monkeypatch.setattr(api.unit_candidates_mod, "find_candidates", real)
        assert (await ac.get("/api/source-registrations/candidates")).status_code == 200   # recovery
    s.close()


@pytest.mark.asyncio
async def test_cancel_before_worker_starts_releases_slot(seeded, monkeypatch):
    import asyncio
    from app.api import source_registrations as api
    monkeypatch.setattr(api, "MAX_CANDIDATE_JOBS", 1)
    eng, _ = seeded
    ac, s = await _client(eng, monkeypatch)

    class Hang(_SyncAsAsync):
        async def execute(self, stmt):
            await asyncio.sleep(30)
    from app.infrastructure.database.session import get_session
    ac.__dict__  # noqa
    app = ac._transport.app
    app.dependency_overrides[get_session] = lambda: Hang(s)
    async with ac:
        task = asyncio.create_task(ac.get("/api/source-registrations/candidates"))
        await asyncio.sleep(0.2)
        assert api._candidate_jobs == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert api._candidate_jobs == 0                        # no worker was ever started: slot returned at once
    s.close()
