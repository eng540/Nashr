import pytest
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.source_connectors import transcript as tr
from app.domain.source_errors import SourceError
from app.domain.unit_candidates import StoredItem, build_units
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from tests.unit.test_source_model_constraints import _SyncAsAsync

SRT = """1
00:00:01,000 --> 00:00:03,500
الخرسانة المسلحة تحتاج

2
00:00:03,600 --> 00:00:06,000
<i>معالجة بالماء</i> لمدة سبعة ايام بعد الصب.

3
00:00:06,100 --> 00:00:08,000
كيف نحسب كمية حديد التسليح؟
"""
VTT = """WEBVTT

NOTE this is a comment
spanning lines

STYLE
::cue { color: red }

intro
00:01.000 --> 00:03.000 align:start
{\\an8}الاسمنت البورتلاندي ينتج
من الحجر الجيري.

00:03.100 --> 00:05.000
<c.yellow>الاسمنت</c> البورتلاندي
"""


def test_srt_cues_joined_into_whole_sentences_and_tags_stripped():
    it = tr.import_transcript("v1", SRT, "درس")[0]
    assert it.content == "الخرسانة المسلحة تحتاج معالجة بالماء لمدة سبعة ايام بعد الصب. كيف نحسب كمية حديد التسليح؟"
    units, _ = build_units([StoredItem("i", "r", it.content, it.content_sha256)])
    assert [u.kind for u in units] == ["statement", "question"]       # a sentence spanning cues stays whole
    assert "<" not in it.content and "00:" not in it.content


def test_vtt_header_note_style_identifier_and_inline_cue_settings_ignored():
    it = tr.import_transcript("v2", VTT)[0]
    assert it.content == "الاسمنت البورتلاندي ينتج من الحجر الجيري. الاسمنت البورتلاندي"
    assert "NOTE" not in it.content and "color" not in it.content and "intro" not in it.content and "align" not in it.content


def test_rolling_duplicate_cues_collapse_but_distinct_repeats_later_remain():
    t = "00:00:01,000 --> 00:00:02,000\nمرحبا بكم\n\n00:00:02,000 --> 00:00:03,000\nمرحبا بكم\n\n00:00:03,000 --> 00:00:04,000\nاهلا\n\n00:00:04,000 --> 00:00:05,000\nمرحبا بكم\n"
    assert tr.parse_cues(t) == ["مرحبا بكم", "اهلا", "مرحبا بكم"]


def test_not_a_transcript_and_empty_are_distinct_reason_codes_and_hash_is_stable():
    with pytest.raises(SourceError) as e:
        tr.import_transcript("v", "just some prose with no timestamps at all")
    assert e.value.code == "CONTENT_UNREADABLE"
    with pytest.raises(SourceError) as e:
        tr.import_transcript("v", "1\n00:00:01,000 --> 00:00:02,000\n<i></i>\n")
    assert e.value.code == "CONTENT_EMPTY"
    with pytest.raises(ValueError):
        tr.import_transcript(" ", SRT)
    a, b = tr.import_transcript("v", SRT)[0], tr.import_transcript("v", SRT.replace("\n", "\r\n"))[0]
    assert a.content_sha256 == b.content_sha256                       # CRLF does not change identity


def test_hostile_input_is_linear_and_bounded():
    big = "00:00:01,000 --> 00:00:02,000\n" + ("<" * 200000) + "\n"
    big += "00:00:03,000 --> 00:00:04,000\n" + "x " * 100000 + "\n"
    import time
    t0 = time.monotonic()
    tr.parse_cues(big * 5)
    assert time.monotonic() - t0 < 8   # linear-time guard; a quadratic regex would take minutes


@pytest.mark.asyncio
async def test_upload_through_real_route_to_stored_item_and_candidates(tmp_path, monkeypatch):
    from app.api import source_registrations as api
    from app.infrastructure.database.session import get_session
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    SourceRegistrationModel.__table__.create(eng); SourceItemModel.__table__.create(eng)
    s = Session(eng)

    class W(_SyncAsAsync):
        async def refresh(self, o): self.s.refresh(o)
    app = FastAPI(); app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: W(s)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        r = await ac.post("/api/source-registrations", json={"connector_kind": "transcript", "locator": "lesson-1", "display_name": "درس"})
        assert r.status_code == 201, r.text
        rid = r.json()["id"]
        bad = await ac.post(f"/api/source-registrations/{rid}/upload", files={"file": ("a.srt", "no cues here".encode())})
        assert bad.status_code == 200 and bad.json()["counts"] == {"error": "CONTENT_UNREADABLE"}
        ok = await ac.post(f"/api/source-registrations/{rid}/upload", files={"file": ("a.srt", SRT.encode("utf-8"))})
        assert ok.status_code == 200 and ok.json()["counts"]["NEW"] == 1 and ok.json()["last_sync_status"] == "SUCCESS"
        again = await ac.post(f"/api/source-registrations/{rid}/upload", files={"file": ("a.srt", SRT.encode("utf-8"))})
        assert again.json()["counts"]["UNCHANGED"] == 1                # idempotent
        cp1256 = SRT.encode("cp1256")
        r2 = await ac.post("/api/source-registrations", json={"connector_kind": "transcript", "locator": "lesson-2", "display_name": "درس2"})
        up = await ac.post(f"/api/source-registrations/{r2.json()['id']}/upload", data={"charset": "windows-1256"}, files={"file": ("b.srt", cp1256)})
        assert up.json()["counts"]["NEW"] == 1                         # declared legacy Arabic charset works
    assert s.query(SourceItemModel).count() == 2
    s.close()
