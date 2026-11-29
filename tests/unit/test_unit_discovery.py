from app.domain import unit_discovery as ud
from app.domain.unit_candidates import StoredItem


def _it(i, reg, text, sha=None):
    return StoredItem(f"i{i}", reg, text, sha or f"sha{i}")


Q = "How do I register a new source for the weekly sync job?"


def test_recurring_question_across_items_has_provenance_and_review_flag():
    r = ud.discover_from_items([_it(1, "r1", Q), _it(2, "r2", Q)])
    rec = [f for f in r["findings"] if f["category"] == "recurring_question"]
    assert len(rec) == 1 and rec[0]["review_only"] is True
    assert {e["item_id"] for e in rec[0]["evidence"]} == {"i1", "i2"}
    assert {e["registration_id"] for e in rec[0]["evidence"]} == {"r1", "r2"}
    assert {e["content_sha256"] for e in rec[0]["evidence"]} == {"sha1", "sha2"}
    assert r["review_only"] is True


def test_gap_is_scoped_to_examined_subset_and_statements_are_not_claims():
    r = ud.discover_from_items([_it(1, "r1", Q), _it(2, "r1", "The sync job runs every night at midnight.")])
    cats = [f["category"] for f in r["findings"]]
    assert cats == ["knowledge_gap"] and "examined subset" in r["findings"][0]["note"]


def test_missing_upstream_items_skipped_and_empty_input():
    gone = StoredItem("i9", "r1", Q, "s", missing_upstream=True)
    assert ud.discover_from_items([gone])["findings"] == []
    assert ud.discover_from_items([])["coverage"]["units_total"] == 0


def test_bounds_reported(monkeypatch):
    monkeypatch.setattr(ud, "MAX_QUESTIONS", 2)
    items = [_it(i, "r1", f"What is topic number {i} about in this source material?") for i in range(5)]
    r = ud.discover_from_items(items)
    assert r["limits"]["questions_capped"] is True and r["coverage"]["questions_used"] == 2
    assert sum(f["category"] == "knowledge_gap" for f in r["findings"]) == 2  # only the kept questions are analysed
    r = ud.discover_from_items(items, max_findings=1)
    assert len(r["findings"]) == 1 and r["limits"]["findings_capped"] is True


def test_nothing_merged_or_mutated():
    items = [_it(1, "r1", Q), _it(2, "r2", Q)]
    before = list(items)
    ud.discover_from_items(items)
    assert items == before


import pytest
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from tests.unit.test_unit_candidates import _client


@pytest.mark.asyncio
async def test_route_findings_opt_in_inactive_and_missing_excluded(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    SourceRegistrationModel.__table__.create(eng); SourceItemModel.__table__.create(eng)
    ids = {}
    with Session(eng) as s:
        for name, active in (("r1", True), ("r2", True), ("off", False)):
            r = SourceRegistrationModel(id=uuid4(), connector_kind="rss", locator=f"https://e.org/{name}",
                                        display_name=name, active=active)
            s.add(r); ids[name] = r.id
        s.flush()
        for reg, ext, missing in (("r1", "a", False), ("r2", "b", False), ("r1", "gone", True), ("off", "hid", False)):
            s.add(SourceItemModel(id=uuid4(), registration_id=ids[reg], external_id=ext, title="t", content=Q,
                                  content_sha256="sha-" + ext, mime_type="text/plain", missing_upstream=missing,
                                  updated_at=datetime.now(timezone.utc)))
            ids[ext] = None
        s.commit()
        rows = {r.external_id: str(r.id) for r in s.query(SourceItemModel)}
    ac, s = await _client(eng, monkeypatch)
    async with ac:
        plain = (await ac.get("/api/source-registrations/candidates")).json()
        full = (await ac.get("/api/source-registrations/candidates?include_findings=true")).json()
    s.close()
    assert "discovery" not in plain
    d = full["discovery"]
    assert d["review_only"] is True and d["coverage"]["units_total"] == 2
    rec = [f for f in d["findings"] if f["category"] == "recurring_question"]
    assert len(rec) == 1
    assert {e["item_id"] for e in rec[0]["evidence"]} == {rows["a"], rows["b"]}
    assert rows["gone"] not in str(d) and rows["hid"] not in str(d)
