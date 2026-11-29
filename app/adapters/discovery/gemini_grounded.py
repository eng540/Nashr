"""Offline-first Gemini Google-Search-grounded OpportunityProvider (M3). NOT wired, default off, never called by the app.

Sources are taken ONLY from the response's grounding metadata (the web chunks the search tool returned), never from URLs
the model writes in its text. The model's JSON refers to chunks by index; an item that cites no real chunk is dropped and
the batch then fails the five-item contract, which the route turns into an Arabic blocker. Whether the cited pages support the
claim is NOT verified here. Grounding is a paid-tier Gemini feature (see the pricing page); activating this adapter, giving it
a client or key, or wiring ``get_provider`` is a user decision. The prompt is injected by the caller (the project pins prompts in
the Control Plane), so no prompt text lives in this module. Grounding URIs are what the search tool returned (documented to be redirect links on a Google domain, with the site name as title):
their lifetime and whether they resolve to a stable page is NOT verified, so the UI must not promise a permanent link.
All calls go through gemini_policy (the single generate path).
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from app.adapters.gemini_policy import generate_content_async
from app.application.topic_discovery import MAX_RATIONALE, MAX_SOURCES, MAX_TEXT, MAX_TITLE, MAX_URL, Opportunity, SourceRef

MAX_RESPONSE_CHARS = 50_000
MAX_CHUNKS = 40


def _chunks(response: Any) -> list[SourceRef]:
    out: list[SourceRef] = []
    for cand in (getattr(response, "candidates", None) or [])[:1]:
        meta = getattr(cand, "grounding_metadata", None)
        for ch in (getattr(meta, "grounding_chunks", None) or [])[:MAX_CHUNKS]:
            web = getattr(ch, "web", None)
            uri, title = getattr(web, "uri", None), getattr(web, "title", None)
            if not isinstance(uri, str) or not isinstance(title, str):
                out.append(SourceRef("", ""))   # keep indexes aligned; an empty ref is never accepted
                continue
            p = urlparse(uri)
            ok = p.scheme in ("http", "https") and bool(p.netloc) and len(uri) <= MAX_URL and bool(title.strip())
            out.append(SourceRef(title.strip()[:MAX_TITLE], uri) if ok else SourceRef("", ""))
    return out


def parse_response(response: Any) -> list[Opportunity]:
    """Return the items whose every cited index is a real grounded chunk. Any malformed input gives []."""
    text = getattr(response, "text", None)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_RESPONSE_CHARS:
        return []
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    chunks = _chunks(response)
    items: list[Opportunity] = []
    for d in data[:20]:
        if not isinstance(d, dict):
            continue
        q, r, idx = d.get("question"), d.get("rationale"), d.get("source_indexes")
        if not isinstance(q, str) or not isinstance(r, str) or not isinstance(idx, list) or not idx or len(q) > MAX_TEXT or len(r) > MAX_RATIONALE:
            continue
        refs: list[SourceRef] = []
        good = True
        for i in idx[:MAX_SOURCES]:
            if isinstance(i, bool) or not isinstance(i, int) or not (0 <= i < len(chunks)) or not chunks[i].url:
                good = False
                break
            if chunks[i] not in refs:
                refs.append(chunks[i])
        if good and refs:
            items.append(Opportunity(q.strip(), r.strip(), tuple(refs)))
    return items


class GeminiGroundedOpportunityProvider:
    def __init__(self, client: Any, prompt: str, model: str | None = None) -> None:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("a pinned prompt is required")
        self.client, self.prompt, self.model = client, prompt, model

    async def opportunities(self, topic: str) -> list[Opportunity]:
        from google.genai import types
        response = await generate_content_async(
            self.client,
            models=self.model,
            operation="TOPIC_OPPORTUNITIES",
            contents=[self.prompt, f"topic: {topic}"],
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
        )
        return parse_response(response)
