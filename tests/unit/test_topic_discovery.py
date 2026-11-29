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
