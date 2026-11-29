"""Offline fakes only (FIXTURE providers). No network, key or real provider."""
import asyncio
import pytest
from app.application.topic_discovery import Opportunity, SourceRef, discover_topic, validate


def _ops(n=5, **kw):
    return [Opportunity(f"سؤال {i}؟", "سبب", kw.get("sources", (SourceRef("مصدر", f"https://example.test/{i}"),))) for i in range(n)]


class Fake:
    def __init__(self, items=None, exc=None, delay=0):
        self.items, self.exc, self.delay, self.calls = items, exc, delay, 0
    async def opportunities(self, topic):
        self.calls += 1
        if self.delay: await asyncio.sleep(self.delay)
        if self.exc: raise self.exc
        return self.items


def run(c): return asyncio.run(c)


def test_ok_five_with_sources_flags_unverified():
    r = run(discover_topic(Fake(_ops()), "الذكاء"))
    assert r["status"] == "ok" and len(r["opportunities"]) == 5 and r["sources_verified"] is False
    assert all(o["sources"] for o in r["opportunities"])


@pytest.mark.parametrize("exc", [RuntimeError("boom secret-key-123"), ConnectionError("x"), ValueError("y")])
def test_outage_is_blocker_not_exception_and_leaks_nothing(exc):
    r = run(discover_topic(Fake(exc=exc), "t"))
    assert r["status"] == "blocked" and r["blocker"]["code"] == "provider_unavailable" and r["opportunities"] == []
    assert "secret" not in str(r)


def test_timeout_is_blocker():
    r = run(discover_topic(Fake(_ops(), delay=1), "t", timeout_s=0.05))
    assert r["blocker"]["code"] == "provider_timeout"


def test_not_configured_and_bad_topic_do_not_call():
    f = Fake(_ops())
    assert run(discover_topic(None, "t"))["blocker"]["code"] == "provider_not_configured"
    assert run(discover_topic(f, "  "))["blocker"]["code"] == "bad_topic"
    assert run(discover_topic(f, "x" * 501))["blocker"]["code"] == "bad_topic" and f.calls == 0


def test_contract_violations_blocked():
    assert validate(_ops(4)) == "wrong_count" and validate(_ops(6)) == "wrong_count"
    assert validate(_ops(sources=())) == "missing_or_bad_source"
    assert validate(_ops(sources=(SourceRef("m", "javascript:alert(1)"),))) == "missing_or_bad_source"
    assert validate(_ops(sources=(SourceRef("", "https://a.test"),))) == "missing_or_bad_source"
    d = _ops(); d[1] = d[0]
    assert validate(d) == "duplicate_question"
    b = _ops(); b[2] = Opportunity("  ", "r", b[2].sources)
    assert validate(b) == "bad_item"
    assert run(discover_topic(Fake(_ops(3)), "t"))["blocker"]["code"] == "provider_invalid_wrong_count"


@pytest.mark.parametrize("bad", [
    "text", [{"question": "q"}] * 5, None, 5,
    [Opportunity("q%d" % i, "r", ("https://a.test",)) for i in range(5)],        # sources are plain strings
    [Opportunity("q%d" % i, "r", 7) for i in range(5)],                          # sources not a sequence
    [Opportunity(i, "r", (SourceRef("m", "https://a.test"),)) for i in range(5)],  # question not str
    [Opportunity("q%d" % i, "r", (SourceRef("m", 5),)) for i in range(5)],
])
def test_wrong_shapes_are_blockers_not_exceptions(bad):
    r = run(discover_topic(Fake(bad), "t"))
    assert r["status"] == "blocked" and r["blocker"]["code"].startswith("provider_invalid_") and "Error" not in str(r)


def test_output_bounds():
    ok = (SourceRef("m", "https://a.test"),)
    def one(**kw):
        b = _ops(); b[0] = Opportunity("q0؟", kw.get("r", "r"), kw.get("s", ok)); return b
    assert validate(one()) is None
    assert validate(one(r="x" * 1000)) is None and validate(one(r="x" * 1001)) == "bad_item"
    assert validate(one(s=ok * 5)) is None and validate(one(s=ok * 6)) == "missing_or_bad_source"
    assert validate(one(s=(SourceRef("t" * 301, "https://a.test"),))) == "missing_or_bad_source"
    assert validate(one(s=(SourceRef("m", "https://a.test/" + "x" * 2000),))) == "missing_or_bad_source"
    big = [Opportunity("q%d" % i, "x" * 5_000_000, ok) for i in range(5)]
    assert run(discover_topic(Fake(big), "t"))["blocker"]["code"] == "provider_invalid_bad_item"


def test_dedupe_normalises_case_space_width():
    b = _ops(); b[1] = Opportunity("  ABC   def ", "r", b[1].sources); b[0] = Opportunity("abc def", "r", b[0].sources)
    assert validate(b) == "duplicate_question"
    b[1] = Opportunity("ＡＢＣ DEF", "r", b[1].sources)
    assert validate(b) == "duplicate_question"


def test_cancel_and_systemexit_propagate():
    async def go():
        t = asyncio.create_task(discover_topic(Fake(_ops(), delay=5), "t"))
        await asyncio.sleep(0.05); t.cancel()
        with pytest.raises(asyncio.CancelledError): await t
    run(go())
    with pytest.raises(SystemExit): run(discover_topic(Fake(exc=SystemExit()), "t"))


def test_padded_question_bounded_on_raw_length():
    b = _ops(); b[0] = Opportunity(" " * 5_000_000 + "سؤال؟", "r", b[0].sources)
    assert validate(b) == "bad_item"
    b[0] = Opportunity(" " * 400 + "سؤال؟", "r", b[0].sources)
    assert validate(b) is None
    assert run(discover_topic(Fake([Opportunity(" " * 5_000_000 + "q", "r", _ops()[0].sources)] + _ops(4)), "t"))["blocker"]["code"] == "provider_invalid_bad_item"
