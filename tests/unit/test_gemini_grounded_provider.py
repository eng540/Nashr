"""Offline tests for the grounded provider adapter: fake client only, no network, no key."""
import json
from types import SimpleNamespace as NS

import pytest

from app.adapters.discovery.gemini_grounded import GeminiGroundedOpportunityProvider, parse_response
from app.application.topic_discovery import discover_topic


def chunk(uri, title="example.org"):
    return NS(web=NS(uri=uri, title=title))


def resp(items, chunks):
    return NS(text=json.dumps(items), candidates=[NS(grounding_metadata=NS(grounding_chunks=chunks))])


CH = [chunk(f"https://example.org/{i}") for i in range(5)]
GOOD = [{"question": f"سؤال {i}؟", "rationale": "سبب", "source_indexes": [i]} for i in range(5)]


class FakeClient:
    def __init__(self, response=None, exc=None):
        self.calls, self._r, self._e = [], response, exc
        self.models = NS(generate_content=self._gen)

    def _gen(self, **kw):
        self.calls.append(kw)
        if self._e:
            raise self._e
        return self._r


@pytest.fixture(autouse=True)
def one_attempt(monkeypatch):
    monkeypatch.setenv("GEMINI_RETRY_MAX_ATTEMPTS", "1")


@pytest.mark.asyncio
async def test_five_grounded_items_pass_the_contract_and_use_the_search_tool():
    c = FakeClient(resp(GOOD, CH))
    out = await discover_topic(GeminiGroundedOpportunityProvider(c, "pinned prompt"), "موضوع")
    assert out["status"] == "ok" and len(out["opportunities"]) == 5
    assert out["opportunities"][0]["sources"][0]["url"] == "https://example.org/0"
    assert out["sources_verified"] is False
    cfg = c.calls[0]["config"]
    assert cfg.tools and cfg.tools[0].google_search is not None


def test_urls_in_model_text_are_never_sources():
    items = [{"question": "q؟", "rationale": "r", "source_indexes": [0], "url": "https://evil.example/x"}]
    got = parse_response(resp(items, [chunk("https://good.example/a")]))
    assert [s.url for s in got[0].sources] == ["https://good.example/a"]


@pytest.mark.parametrize("bad_idx", [[], [9], [-1], [True], ["0"], [None]])
def test_item_without_a_real_chunk_is_dropped(bad_idx):
    assert parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": bad_idx}], CH)) == []


def test_non_http_or_missing_chunk_data_is_rejected():
    bad = [chunk("javascript:alert(1)"), NS(web=None), chunk("https://ok.example/1", title="  ")]
    for i in range(3):
        assert parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": [i]}], bad)) == []


@pytest.mark.parametrize("text", [None, "", "not json", "{}", "[1,2]", "x" * 60_000])
def test_malformed_text_gives_empty(text):
    assert parse_response(NS(text=text, candidates=[])) == []


@pytest.mark.asyncio
async def test_four_items_is_a_contract_blocker_not_a_pass():
    out = await discover_topic(GeminiGroundedOpportunityProvider(FakeClient(resp(GOOD[:4], CH)), "p"), "t")
    assert out["status"] == "blocked" and out["blocker"]["code"] == "provider_invalid_wrong_count"


@pytest.mark.asyncio
async def test_provider_error_becomes_blocker_without_internal_text():
    c = FakeClient(exc=RuntimeError("secret internal detail key=abc"))
    out = await discover_topic(GeminiGroundedOpportunityProvider(c, "p"), "t")
    assert out["status"] == "blocked" and "secret" not in json.dumps(out, ensure_ascii=False)


def test_prompt_is_required():
    with pytest.raises(ValueError):
        GeminiGroundedOpportunityProvider(FakeClient(), "  ")


def test_route_default_provider_is_still_none():
    from app.api.topic_discovery import get_provider
    assert get_provider() is None


def test_response_over_the_text_cap_is_rejected_even_if_valid_json():
    from app.adapters.discovery.gemini_grounded import MAX_RESPONSE_CHARS
    pad = "x" * (MAX_RESPONSE_CHARS + 10)
    items = [{"question": "q؟", "rationale": "r", "source_indexes": [0], "pad": pad}]
    r = resp(items, [chunk("https://a.example/1")])
    assert len(r.text) > MAX_RESPONSE_CHARS and parse_response(r) == []
    ok = resp([{"question": "q؟", "rationale": "r", "source_indexes": [0]}], [chunk("https://a.example/1")])
    assert len(parse_response(ok)) == 1


def test_chunks_beyond_the_cap_are_not_citable():
    from app.adapters.discovery.gemini_grounded import MAX_CHUNKS
    chunks = [chunk(f"https://a.example/{i}") for i in range(MAX_CHUNKS + 5)]
    assert parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": [MAX_CHUNKS]}], chunks)) == []
    assert len(parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": [MAX_CHUNKS - 1]}], chunks))) == 1


def test_only_the_first_max_sources_indexes_are_read():
    from app.application.topic_discovery import MAX_SOURCES
    chunks = [chunk(f"https://a.example/{i}") for i in range(MAX_SOURCES + 3)]
    got = parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": list(range(MAX_SOURCES + 2))}], chunks))
    assert len(got[0].sources) == MAX_SOURCES
    # a bad index beyond the cap is not read, so it cannot veto the item
    got = parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": list(range(MAX_SOURCES)) + [999]}], chunks))
    assert len(got) == 1


@pytest.mark.parametrize("uri", ["javascript://host/x", "ftp://host/x", "file://host/x", "data://host/x"])
def test_non_http_scheme_with_a_host_is_rejected(uri):
    assert parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": [0]}], [chunk(uri)])) == []


def test_duplicate_chunk_citations_collapse():
    c = chunk("https://a.example/1")
    got = parse_response(resp([{"question": "q؟", "rationale": "r", "source_indexes": [0, 1, 0]}], [c, chunk("https://a.example/1")]))
    assert len(got[0].sources) == 1
