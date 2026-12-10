"""Official-source suggestions for idea candidates (read-only, pure functions).

A suggestion is a ranking aid for the owner/editor, never a verification: lexical overlap
cannot prove a claim. Only items whose URL host is on the official allowlist are ever
suggested; anything unconfirmed is excluded until it is added to the list on purpose.
No secondary sources, no I/O, no persistence.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from app.domain.claim_grounding import normalize
from app.domain.content_regrounding import fold_digits

# Editable constant. A host is official if it equals an entry or is a subdomain of one.
# Note: the "gov.sa" entry already covers every *.gov.sa host (including sbc.gov.sa). Narrow it
# to the explicit hosts only if the owner wants a stricter rule.
OFFICIAL_DOMAINS: tuple[str, ...] = (
    "gov.sa",
    "momah.gov.sa", "mc.gov.sa", "mot.gov.sa", "haj.gov.sa",
)
# Removed 2026-12-10: "gastat.gov.sa" and "sce.org.sa" have no DNS record (GASTAT's real site is
# stats.gov.sa, already under gov.sa). A dead non-gov.sa name such as sce.org.sa could be registered
# by anyone later, so it must not stay on the list. The Saudi Council of Engineers site is saudieng.sa
# (not under gov.sa); it is excluded until the owner decides to allow it, narrowest form "www.saudieng.sa".

MAX_SUGGESTIONS = 5
EXCERPT_CHARS = 200
MIN_TOKEN_LEN = 3
_STOP = frozenset(normalize(w) for w in (
    "في من على إلى عن مع هذا هذه ذلك التي الذي أو ثم كل بين حول عند بعد قبل لدى هي هو كما"
).split())


def is_official_url(url: str) -> bool:
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme not in ("http", "https") or not host:
        return False
    return any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS)


def _tokens(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for t in normalize(fold_digits(text)).split():
        if (len(t) >= MIN_TOKEN_LEN or t.isdigit()) and t not in _STOP:
            seen.setdefault(t)
    return list(seen)


@dataclass(frozen=True)
class SourceItem:
    name: str
    url: str
    title: str
    content: str


def suggest_sources(query: str, items: list[SourceItem], limit: int = MAX_SUGGESTIONS) -> list[dict]:
    """Rank official items by distinct query tokens found in title (x2) and content."""
    q = _tokens(query)
    if not q:
        return []
    out: list[dict] = []
    for it in items:
        if not is_official_url(it.url):
            continue
        title_n = normalize(fold_digits(it.title))
        body_n = normalize(fold_digits(it.content))
        title_hits = [t for t in q if t in title_n]
        body_hits = [t for t in q if t in body_n]
        matched = list(dict.fromkeys(title_hits + body_hits))
        if not matched:
            continue
        score = round((2 * len(title_hits) + len(body_hits)) / (3 * len(q)), 4)
        raw = (it.content or "").strip()
        first = fold_digits(raw).find(matched[0])
        start = max(0, first - 60) if first >= 0 else 0
        excerpt = raw[start:start + EXCERPT_CHARS]
        out.append({"name": it.name, "url": it.url, "excerpt": excerpt, "score": score,
                    "matched_terms": matched})
    out.sort(key=lambda s: (-s["score"], s["url"]))
    return out[:limit]


def merge_official_sources(metadata: dict | None, sources: list[dict], verified_at: str,
                           clear_needs_source: bool = False) -> tuple[dict, list[dict]]:
    """Return (new_metadata, added). Keeps every existing key, dedups on url, never mutates the input.

    `added` is empty when every url is already attached; the caller then skips the write.
    needs_source is cleared only when asked and only if something is attached afterwards."""
    meta = dict(metadata or {})
    existing = [s for s in (meta.get("official_sources") or []) if isinstance(s, dict)]
    have = {s.get("url") for s in existing}
    added: list[dict] = []
    for s in sources:
        if s["url"] in have:
            continue
        have.add(s["url"])
        added.append({"name": s["name"], "url": s["url"], "verified_at": verified_at})
    if not added:
        return meta, []
    meta["official_sources"] = existing + added
    if clear_needs_source:
        meta["needs_source"] = False
    return meta, added
