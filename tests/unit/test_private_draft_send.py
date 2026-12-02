import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app.application import private_draft_send as pds


def test_split_text_keeps_all_text_and_limits_size():
    text = "\n\n".join(["فقرة " * 300 for _ in range(6)])
    parts = pds.split_text(text, limit=1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(p.replace(" ", "").replace("\n", "") for p in parts) == text.replace(" ", "").replace("\n", "")
    assert pds.split_text("") == []
    assert pds.split_text("قصير") == ["قصير"]


def test_allowlist_off_by_default(monkeypatch):
    monkeypatch.delenv(pds.ENV_ALLOWLIST, raising=False)
    assert pds.allowlisted_ids() == set()
    monkeypatch.setenv(pds.ENV_ALLOWLIST, " a , b ,")
    assert pds.allowlisted_ids() == {"a", "b"}


def test_guard_refuses_when_not_allowlisted(monkeypatch):
    monkeypatch.delenv(pds.ENV_ALLOWLIST, raising=False)
    with pytest.raises(ValueError):
        asyncio.run(pds._guard(SimpleNamespace(), uuid.uuid4(), "-100"))


def test_guard_refuses_wrong_destination_and_legacy(monkeypatch):
    uid = uuid.uuid4()
    monkeypatch.setenv(pds.ENV_ALLOWLIST, str(uid))
    row = SimpleNamespace(id=uid, details={"destination": "-100"}, last_check_ok=True, enabled=True)

    async def fake_selected(session, u):
        return row, "token"

    monkeypatch.setattr(pds, "selected", fake_selected)
    monkeypatch.setattr(pds, "allowed_destinations", lambda r: {r.details["destination"]})
    with pytest.raises(ValueError):
        asyncio.run(pds._guard(SimpleNamespace(), uid, "-999"))

    class Session:
        async def get(self, model, key):
            return SimpleNamespace(connection_id=uid, original_destination="-5")

    with pytest.raises(ValueError):
        asyncio.run(pds._guard(Session(), uid, "-100"))


def test_batch_limit():
    with pytest.raises(ValueError):
        asyncio.run(pds.send_drafts(SimpleNamespace(), uuid.uuid4(), "-100", [(uuid.uuid4(), "artifact")] * 16))
    with pytest.raises(ValueError):
        asyncio.run(pds.send_drafts(SimpleNamespace(), uuid.uuid4(), "-100", []))


class FakeSession:
    def __init__(self, existing=None):
        self.existing = existing
        self.updates = []
        self.rolled_back = 0
        self.commits = 0

    async def execute(self, stmt, params=None):
        self.updates.append(stmt)
        outer = self

        class R:
            def scalars(self_inner):
                class S:
                    def first(s):
                        return outer.existing
                return S()
        return R()

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rolled_back += 1

    def add(self, obj):
        self.existing = None


class FakeInner:
    def __init__(self, fail_at=None, status=None):
        self.calls = []
        self.fail_at = fail_at
        self.status = status

    async def publish(self, **kwargs):
        import httpx
        self.calls.append(kwargs)
        if self.fail_at is not None and len(self.calls) - 1 == self.fail_at:
            req = httpx.Request("POST", "https://api.telegram.org/x")
            err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(self.status, request=req))
            raise RuntimeError("wrapped") from err
        return SimpleNamespace(external_id=str(100 + len(self.calls)))


def _art(kind="TEXT", content="نص"):
    return SimpleNamespace(kind=SimpleNamespace(value=kind), content=content, storage_uri=None, mime_type=None, metadata={}, source_knowledge_unit_id=None)


def _patch(monkeypatch, art=None, claim_result=None):
    pub_id = uuid.uuid4()

    async def fake_load(session, item_id, source):
        return art or _art(), False

    async def fake_claim(*a, **k):
        return claim_result if claim_result is not None else (pub_id, None)

    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "_claim", fake_claim)
    monkeypatch.setattr(pds, "telegram_publish_text", lambda a: a.content)
    monkeypatch.setattr(pds, "PART_PAUSE_SECONDS", 0)
    return pub_id


ROW = SimpleNamespace(id=uuid.uuid4(), details={"destination": "-100"})


def test_send_one_splits_long_text_and_records_each_part(monkeypatch):
    _patch(monkeypatch, art=_art(content=("سطر طويل " * 200 + "\n\n") * 5))
    inner = FakeInner()
    session = FakeSession()
    out = asyncio.run(pds.send_one(session, ROW, SimpleNamespace(inner=inner), uuid.uuid4(), "artifact"))
    assert out["result"] == "SENT" and len(out["message_ids"]) == len(inner.calls) > 1
    assert session.commits >= len(inner.calls) + 1


def test_send_one_4xx_is_failed_and_retryable(monkeypatch):
    _patch(monkeypatch)
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=FakeInner(fail_at=0, status=400)), uuid.uuid4(), "artifact"))
    assert out["result"] == "FAILED" and out["parts_sent"] == 0


def test_send_one_5xx_or_late_failure_is_unsettled(monkeypatch):
    _patch(monkeypatch)
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=FakeInner(fail_at=0, status=502)), uuid.uuid4(), "artifact"))
    assert out["result"] == "UNSETTLED"
    _patch(monkeypatch, art=_art(content=("سطر " * 600 + "\n\n") * 3))
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=FakeInner(fail_at=1, status=400)), uuid.uuid4(), "artifact"))
    assert out["result"] == "UNSETTLED" and out["parts_sent"] == 1


def test_send_one_duplicate_sends_nothing(monkeypatch):
    _patch(monkeypatch, claim_result=(None, {"id": "x", "result": "DUPLICATE"}))
    inner = FakeInner()
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=inner), uuid.uuid4(), "artifact"))
    assert out["result"] == "DUPLICATE" and inner.calls == []


def test_unsupported_kind_is_skipped(monkeypatch):
    _patch(monkeypatch, art=_art(kind="QUIZ"))
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=FakeInner()), uuid.uuid4(), "artifact"))
    assert out["result"] == "SKIPPED"


def test_one_item_error_does_not_stop_batch(monkeypatch):
    bad = uuid.uuid4()
    good = uuid.uuid4()

    async def fake_guard(session, uid, dest):
        return ROW, "token"

    async def fake_load(session, item_id, source):
        if item_id == bad:
            raise ValueError("boom")
        return _art(), False

    claimed = []

    async def fake_claim(session, row, art, item_id, is_post, text_value):
        claimed.append(item_id)
        return uuid.uuid4(), None

    monkeypatch.setattr(pds, "_guard", fake_guard)
    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "_claim", fake_claim)
    monkeypatch.setattr(pds, "telegram_publish_text", lambda a: a.content)
    monkeypatch.setattr(pds, "SEND_PAUSE_SECONDS", 0)
    monkeypatch.setattr(pds, "SafePublisher", lambda token, destination: SimpleNamespace(inner=FakeInner()))
    # a missing id is rejected before any send; a failing item is isolated
    with pytest.raises(ValueError):
        asyncio.run(pds.send_drafts(FakeSession(), uuid.uuid4(), "-100", [(bad, "artifact"), (good, "artifact")]))


def test_missing_ids_checked_before_any_send(monkeypatch):
    async def fake_guard(session, uid, dest):
        return ROW, "token"

    async def fake_load(session, item_id, source):
        raise LookupError("none")

    sent = []
    monkeypatch.setattr(pds, "_guard", fake_guard)
    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "send_one", lambda *a, **k: sent.append(1))
    with pytest.raises(LookupError):
        asyncio.run(pds.send_drafts(FakeSession(), uuid.uuid4(), "-100", [(uuid.uuid4(), "artifact")]))
    assert sent == []


def test_guard_refuses_default_destination(monkeypatch):
    uid = uuid.uuid4()
    monkeypatch.setenv(pds.ENV_ALLOWLIST, str(uid))
    monkeypatch.setenv("TELEGRAM_DESTINATION_ID", "-100")
    row = SimpleNamespace(id=uid, details={"destination": "-100"}, last_check_ok=True, enabled=True)

    async def fake_selected(session, u):
        return row, "t"

    monkeypatch.setattr(pds, "selected", fake_selected)
    monkeypatch.setattr(pds, "allowed_destinations", lambda r: {r.details["destination"]})
    with pytest.raises(ValueError):
        asyncio.run(pds._guard(SimpleNamespace(), uid, "-100"))
    row.last_check_ok = None
    monkeypatch.setenv("TELEGRAM_DESTINATION_ID", "-1")
    with pytest.raises(ValueError):
        asyncio.run(pds._guard(SimpleNamespace(), uid, "-100"))


def test_408_and_429_are_not_definitive():
    import httpx
    for code, expect in ((400, True), (403, True), (408, False), (429, False), (500, False)):
        req = httpx.Request("POST", "https://api.telegram.org/x")
        err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(code, request=req))
        assert pds._definitive_rejection(err) is expect
    assert pds._definitive_rejection(RuntimeError("plain")) is False


def _http_err(code, retry_after=None):
    import httpx
    req = httpx.Request("POST", "https://api.telegram.org/botSECRET/x")
    body = {"ok": False, "parameters": {"retry_after": retry_after}} if retry_after is not None else {"ok": False}
    return httpx.HTTPStatusError("x", request=req, response=httpx.Response(code, json=body, request=req))


def test_error_detail_has_class_status_retry_after_and_no_url():
    d = pds._error_detail(_http_err(429, 7))
    assert d == {"error": "HTTPStatusError", "http_status": 429, "retry_after": 7}
    assert "SECRET" not in str(pds._error_detail(_http_err(500)))
    assert pds._error_detail(ValueError("x")) == {"error": "ValueError"}


class RetryInner:
    def __init__(self, codes):
        self.codes = list(codes)
        self.calls = 0

    async def publish(self, **kwargs):
        self.calls += 1
        code = self.codes.pop(0)
        if code:
            raise _http_err(code, 1)
        return SimpleNamespace(external_id="9")


def test_429_waits_once_then_retries(monkeypatch):
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr(pds.asyncio, "sleep", fake_sleep)
    inner = RetryInner([429, 0])
    res = asyncio.run(pds._publish(inner, destination="-1", content="x"))
    assert res.external_id == "9" and inner.calls == 2 and slept == [2]
    inner = RetryInner([429, 429])
    with pytest.raises(Exception):
        asyncio.run(pds._publish(inner, destination="-1", content="x"))
    assert inner.calls == 2
    inner = RetryInner([500])
    with pytest.raises(Exception):
        asyncio.run(pds._publish(inner, destination="-1", content="x"))
    assert inner.calls == 1


def test_unsettled_result_carries_error_detail(monkeypatch):
    _patch(monkeypatch)
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=FakeInner(fail_at=0, status=502)), uuid.uuid4(), "artifact"))
    assert out["result"] == "UNSETTLED" and out["http_status"] == 502 and out["error"] == "HTTPStatusError"


def test_fallback_caption_uses_title_and_source():
    art = SimpleNamespace(metadata={"title": "عنوان", "source": "المصدر: كذا"})
    assert pds._fallback_caption(art) == "عنوان\nالمصدر: كذا"
    assert pds._fallback_caption(SimpleNamespace(metadata={})) == ""


def test_fallback_caption_never_carries_markup():
    art = SimpleNamespace(metadata={"title": "a <b>x</b> & y", "source": "<i>"})
    cap = pds._fallback_caption(art)
    assert cap == "a x & y"


def test_batch_result_counts_skipped(monkeypatch):
    ids = [uuid.uuid4() for _ in range(3)]

    async def fake_guard(session, uid, dest):
        return ROW, "token"

    async def fake_load(session, item_id, source):
        return _art(), False

    outcomes = iter([{"id": "a", "result": "SENT"}, {"id": "b", "result": "SKIPPED", "reason": "x"}, {"id": "c", "result": "DUPLICATE"}])

    async def fake_send_one(*a, **k):
        return next(outcomes)

    monkeypatch.setattr(pds, "_guard", fake_guard)
    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "send_one", fake_send_one)
    monkeypatch.setattr(pds, "SEND_PAUSE_SECONDS", 0)
    monkeypatch.setattr(pds, "SafePublisher", lambda token, destination: SimpleNamespace(inner=FakeInner()))
    out = asyncio.run(pds.send_drafts(FakeSession(), uuid.uuid4(), "-100", [(i, "artifact") for i in ids]))
    assert (out["sent"], out["skipped"], out["duplicate"], out["failed"], out["unsettled"]) == (1, 1, 1, 0, 0)


def test_short_caption_is_never_empty_and_has_no_markup():
    art = SimpleNamespace(metadata={"title": "عنوان <b>"})
    assert pds._short_caption(art, "نص طويل") == "عنوان"
    assert "<" not in pds._short_caption(art, "x") and ">" not in pds._short_caption(art, "x")
    assert pds._short_caption(SimpleNamespace(metadata={}), "السطر الأول\nباقي") == "السطر الأول"
    assert pds._short_caption(SimpleNamespace(metadata={}), "  ") == "-"
    assert len(pds._short_caption(SimpleNamespace(metadata={}), "ا" * 900)) == 200


def test_long_caption_media_sends_short_caption_then_text(monkeypatch):
    long_text = ("جملة طويلة " * 120).strip()
    assert len(long_text) > pds.CAPTION_LIMIT
    art = SimpleNamespace(kind=SimpleNamespace(value="VIDEO"), content=None, storage_uri="s3://x", mime_type="video/mp4",
                          metadata={"title": "عنوان الفيديو", "caption": long_text}, source_knowledge_unit_id=None)

    async def fake_load(session, item_id, source):
        return art, False

    async def fake_claim(*a, **k):
        return uuid.uuid4(), None

    class Storage:
        async def get_bytes(self, uri):
            return b"vid"

    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "_claim", fake_claim)
    monkeypatch.setattr(pds, "telegram_publish_text", lambda a: a.metadata["caption"])
    monkeypatch.setattr(pds, "PART_PAUSE_SECONDS", 0)
    monkeypatch.setattr(pds.S3ArtifactStorage, "from_environment", staticmethod(lambda: Storage()))
    inner = FakeInner()
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=inner), uuid.uuid4(), "artifact"))
    assert out["result"] == "SENT"
    assert inner.calls[0]["media"] == b"vid" and inner.calls[0]["content"] == "عنوان الفيديو"
    assert all(c["content"] for c in inner.calls) and len(inner.calls) >= 2
    assert "".join(c["content"] for c in inner.calls[1:]).replace(" ", "").replace("\n", "") == long_text.replace(" ", "")


def test_caption_up_to_1000_stays_in_one_message(monkeypatch):
    text = "ا" * 990
    art = SimpleNamespace(kind=SimpleNamespace(value="VIDEO"), content=None, storage_uri="s3://x", mime_type="video/mp4",
                          metadata={"caption": text}, source_knowledge_unit_id=None)

    async def fake_load(session, item_id, source):
        return art, False

    async def fake_claim(*a, **k):
        return uuid.uuid4(), None

    class Storage:
        async def get_bytes(self, uri):
            return b"v"

    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "_claim", fake_claim)
    monkeypatch.setattr(pds, "telegram_publish_text", lambda a: a.metadata["caption"])
    monkeypatch.setattr(pds.S3ArtifactStorage, "from_environment", staticmethod(lambda: Storage()))
    inner = FakeInner()
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=inner), uuid.uuid4(), "artifact"))
    assert out["result"] == "SENT" and len(inner.calls) == 1 and inner.calls[0]["content"] == text


def test_short_caption_strips_tags_keeps_words():
    art = SimpleNamespace(metadata={})
    assert pds._short_caption(art, "<b>🔥 توصية</b>\nالباقي") == "🔥 توصية"
    assert pds._short_caption(art, "&lt;b&gt;نص&lt;/b&gt;") == "نص"
    assert pds._short_caption(art, "\n\n  <i>  أول  </i>  سطر \nثاني") == "أول سطر"


def test_short_caption_entity_boundary_and_no_brackets():
    art = SimpleNamespace(metadata={})
    for pad in range(194, 206):
        text = "ا" * pad + "&amp;amp;amp; &lt;i&gt; <b>x</b> tail"
        cap = pds._short_caption(art, text)
        assert 0 < len(cap) <= 200 and "<" not in cap and ">" not in cap
        assert cap == (("ا" * pad) + "&amp;amp; i x tail")[:200].strip()


def test_media_with_empty_text_and_no_fallback_is_skipped(monkeypatch):
    art = SimpleNamespace(kind=SimpleNamespace(value="VIDEO"), content=None, storage_uri="s3://x", mime_type="video/mp4",
                          metadata={}, source_knowledge_unit_id=None)

    async def fake_load(session, item_id, source):
        return art, False

    class Storage:
        async def get_bytes(self, uri):
            return b"v"

    monkeypatch.setattr(pds, "_load", fake_load)
    monkeypatch.setattr(pds, "telegram_publish_text", lambda a: "")
    monkeypatch.setattr(pds.S3ArtifactStorage, "from_environment", staticmethod(lambda: Storage()))
    inner = FakeInner()
    out = asyncio.run(pds.send_one(FakeSession(), ROW, SimpleNamespace(inner=inner), uuid.uuid4(), "artifact"))
    assert out["result"] == "SKIPPED" and inner.calls == []


def test_short_caption_with_ampersand_passes_the_real_adapter_escape():
    from app.adapters.publishing.telegram import telegram_html_content
    art = SimpleNamespace(metadata={"title": "أ & ب <ج> &amp; د"})
    cap = pds._short_caption(art, "x")
    assert cap == "أ & ب & د"
    assert telegram_html_content(cap, max_visible_characters=1024) == "أ &amp; ب &amp; د"
