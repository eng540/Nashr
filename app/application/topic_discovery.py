"""M3 topic-start discovery: provider interface + contained failure (offline, no provider wired).

A provider turns a topic into candidate opportunities/questions, each with documented external sources.
This module defines the contract and validates what a provider returns. It names no real provider,
holds no key and does no network I/O; only fakes exist (tests). Provider quality and grounding are NOT
verified here. A provider failure, timeout or malformed answer becomes a UI-visible blocker value and
never an exception, so import, source bank and publish paths that do not call this module are unaffected.
"""
from __future__ import annotations

import asyncio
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


def validate(items: list[Opportunity]) -> str | None:
    """Return an error code, or None when the batch meets the contract."""
    if len(items) != REQUIRED_COUNT:
        return "wrong_count"
    seen = set()
    for o in items:
        q = (o.question or "").strip()
        if not q or len(q) > MAX_TEXT or not (o.rationale or "").strip():
            return "bad_item"
        if not o.sources or not all(s.title.strip() and _valid_url(s.url) for s in o.sources):
            return "missing_or_bad_source"
        if q in seen:
            return "duplicate_question"
        seen.add(q)
    return None


async def discover_topic(provider: OpportunityProvider | None, topic: str, *, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    topic = (topic or "").strip()
    if not topic or len(topic) > MAX_TEXT:
        return _blocker("bad_topic", "الموضوع فارغ أو طويل جدا")
    if provider is None:
        return _blocker("provider_not_configured", "مزود الاكتشاف غير مفعل")
    try:
        items = await asyncio.wait_for(provider.opportunities(topic), timeout=timeout_s)
    except asyncio.TimeoutError:
        return _blocker("provider_timeout", "انتهت مهلة مزود الاكتشاف")
    except Exception:  # noqa: BLE001 - contain every provider failure, never leak details
        return _blocker("provider_unavailable", "مزود الاكتشاف غير متاح حاليا")
    err = validate(list(items or []))
    if err:
        return _blocker("provider_invalid_" + err, "رد المزود لا يطابق العقد المطلوب")
    return {"status": "ok", "blocker": None, "review_only": True, "sources_verified": False,
            "opportunities": [{"question": o.question, "rationale": o.rationale,
                               "sources": [{"title": s.title, "url": s.url} for s in o.sources]} for o in items]}
