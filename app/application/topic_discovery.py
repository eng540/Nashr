"""M3 topic-start discovery: provider interface + contained failure (offline, no provider wired).

A provider turns a topic into candidate opportunities/questions, each with documented external sources.
This module defines the contract and validates what a provider returns. It names no real provider,
holds no key and does no network I/O; only fakes exist (tests). Provider quality and grounding are NOT
verified here. A provider failure, timeout or malformed answer becomes a UI-visible blocker value and
never an exception (Exception only: external cancellation and SystemExit propagate). The timeout is an
asyncio-level bound for a well-behaved async client, not a hard guarantee against a provider that blocks the loop
or suppresses cancellation; a real client must be async and bounded itself. Duplicate detection is exact after
NFKC, casefold and whitespace normalisation only: no semantic duplicate claim. No URL is fetched here; any future
fetch must use the existing SSRF guard. Import, source bank and publish paths that do not call this module are unaffected.
"""
from __future__ import annotations

import asyncio
import unicodedata
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

REQUIRED_COUNT = 5
MAX_TEXT = 500
DEFAULT_TIMEOUT_S = 20.0


@dataclass(frozen=True)
class SourceRef:
    title: str
    url: str


@dataclass(frozen=True)
class Opportunity:
    question: str
    rationale: str
    sources: tuple[SourceRef, ...]


class OpportunityProvider(Protocol):
    async def opportunities(self, topic: str) -> list[Opportunity]: ...


def _valid_url(u: str) -> bool:
    p = urlparse(u or "")
    return p.scheme in ("http", "https") and bool(p.netloc)


def _blocker(code: str, message_ar: str) -> dict:
    return {"status": "blocked", "blocker": {"code": code, "message": message_ar}, "opportunities": []}


MAX_RATIONALE = 1000
MAX_TITLE = 300
MAX_URL = 2000
MAX_SOURCES = 5


def _norm(q: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", q).casefold().split())


def validate(items) -> str | None:
    """Return an error code, or None when the batch meets the contract. Never raises on wrong shapes."""
    if not isinstance(items, (list, tuple)) or len(items) != REQUIRED_COUNT:
        return "wrong_count"
    seen = set()
    for o in items:
        if not isinstance(o, Opportunity) or not isinstance(o.question, str) or not isinstance(o.rationale, str):
            return "bad_item"
        q = o.question.strip()
        if not q or len(o.question) > MAX_TEXT or not o.rationale.strip() or len(o.rationale) > MAX_RATIONALE:
            return "bad_item"
        if not isinstance(o.sources, (list, tuple)) or not o.sources or len(o.sources) > MAX_SOURCES:
            return "missing_or_bad_source"
        for sr in o.sources:
            if not isinstance(sr, SourceRef) or not isinstance(sr.title, str) or not isinstance(sr.url, str):
                return "missing_or_bad_source"
            if not sr.title.strip() or len(sr.title) > MAX_TITLE or len(sr.url) > MAX_URL or not _valid_url(sr.url):
                return "missing_or_bad_source"
        key = _norm(q)
        if key in seen:
            return "duplicate_question"
        seen.add(key)
    return None


async def discover_topic(provider: OpportunityProvider | None, topic: str, *, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    topic = (topic or "").strip()
    if not topic or len(topic) > MAX_TEXT:
        return _blocker("bad_topic", "الموضوع فارغ أو طويل جدا")
    if provider is None:
        return _blocker("provider_not_configured", "مزود الاكتشاف غير مفعل")
    try:
        items = await asyncio.wait_for(provider.opportunities(topic), timeout=timeout_s)
        err = validate(items)
    except asyncio.TimeoutError:
        return _blocker("provider_timeout", "انتهت مهلة مزود الاكتشاف")
    except Exception:  # noqa: BLE001 - contain every provider failure, never leak details
        return _blocker("provider_unavailable", "مزود الاكتشاف غير متاح حاليا")
    if err:
        return _blocker("provider_invalid_" + err, "رد المزود لا يطابق العقد المطلوب")
    return {"status": "ok", "blocker": None, "review_only": True, "sources_verified": False,
            "opportunities": [{"question": o.question, "rationale": o.rationale,
                               "sources": [{"title": s.title, "url": s.url} for s in o.sources]} for o in items]}


SEED_UNITS = 5
SEED_UNIT_CHARS = 80


def build_source_seed(title: str, unit_texts: list[str]) -> str:
    """A bounded topic string from a stored source: its name plus the start of its newest saved units.
    This is the ONLY stored content that a source-start would hand a provider; it is shown to the user in the answer.
    Whitespace is collapsed; the result never exceeds MAX_TEXT code points."""
    parts = []
    for t in unit_texts[:SEED_UNITS]:
        c = " ".join((t or "").split())[:SEED_UNIT_CHARS]
        if c:
            parts.append(c)
    head = " ".join((title or "").split())[:100]
    seed = f"{head}: " + " | ".join(parts) if parts else ""
    return seed[:MAX_TEXT]
