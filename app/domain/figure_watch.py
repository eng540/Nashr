"""Figure watch table and diff (phase 3 design, sections 1.4 and 2.2).

The bank relies on a small set of official figures. This module is the watch mechanism: an
editable in-repo table (figure, official page, value currently in use) and a pure diff that
compares newly synced source text against it. A mismatch produces a flag for the owner in the
design's metadata.stale_check shape ({figure, old, new, source_url}; the writer adds
detected_at when it persists). Nothing here writes: flagging DRAFT artifacts is the post-sync
wiring, a separate reviewed slice. The periodic sync itself stays owner-gated
(NASHR_SOURCE_SCHEDULER=1), so this code runs nowhere in production today.

Table limits (design "Risks"): the watch is only as complete as its table. The bank's permits
count and the Hajj/Umrah totals stay uncovered for now: their figures live in GASTAT release
attachments (.xlsx/.pdf) that the web connector cannot read, and ingesting those is an owner
decision (docs/nashr-official-sources-registration-list.md, section E). An uncovered figure
behaves exactly as today: manual review, needs_source.

Matching is deliberately narrow: an item counts only when its URL is the entry's exact page
(not the whole site - GASTAT navigation repeats words like «الأسعار» on every page, docs
section B), every marker token appears, and the page's numbers no longer include the value in
use. "new" is a bounded set of candidate numbers, never a chosen replacement: a lexical diff
cannot prove a figure, the owner decides. A page whose markers or numbers are unread (the
connector may return navigation only) flags nothing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.claim_grounding import normalize
from app.domain.content_regrounding import fold_digits
from app.domain.source_suggestions import is_official_url

MAX_CANDIDATES = 5

_THOUSANDS = re.compile(r"[,\u066c]")
_DECIMAL_AR = "\u066b"
_NUM = re.compile(r"\d[\d,.\u066b\u066c]*\d|\d")


@dataclass(frozen=True)
class FigureWatch:
    """One watched figure: the value the bank uses today and the official page that carries it."""
    figure: str              # human label for the owner, e.g. التغير السنوي في الرقم القياسي لتكلفة البناء (٪)
    url: str                 # exact official page, verified fetchable (registration list section A)
    value: str               # value currently in use; digits only, no thousands separators
    markers: tuple[str, ...]  # normalized substrings that must ALL appear before any number is read


# Editable constant (same pattern as source_suggestions.OFFICIAL_DOMAINS): the owner edits this
# table by PR. Every url must pass is_official_url and must be a page verified to fetch with real
# text; a release page whose figure sits in an .xlsx/.pdf attachment cannot be watched yet.
FIGURE_WATCH: tuple[FigureWatch, ...] = (
    FigureWatch(
        figure="التغير السنوي في الرقم القياسي لتكلفة البناء (٪)",
        url="https://www.stats.gov.sa/ar/w/cci",   # GASTAT CCI page, fetched OK with real text 2026-12-10
        value="2.3",   # annual change the bank cites; reading it as monthly was the 2026-12 audit fix
        markers=("تكلفة", "البناء"),
    ),
)


def _canon(num: str) -> str:
    """Canonical number: thousands separators dropped, Arabic decimal mark folded to '.'."""
    return _THOUSANDS.sub("", num).replace(_DECIMAL_AR, ".")


def _numbers(text: str) -> list[str]:
    """Distinct numbers in order of appearance, digits folded before extraction."""
    out: list[str] = []
    for m in _NUM.finditer(fold_digits(text)):
        c = _canon(m.group(0))
        if c and c not in out:
            out.append(c)
    return out


def diff_items(items, watch: tuple[FigureWatch, ...] = FIGURE_WATCH) -> list[dict]:
    """Compare synced items against the watch table. Pure: no I/O, no persistence, no network.

    items: objects with .url and .content (the shape synced source items already carry, e.g.
    source_suggestions.SourceItem). At most one flag per entry: if ANY item from the entry's
    page still shows the value in use, the entry is quiet. A flag is
    {"figure", "old", "new", "source_url"} with "new" the page's candidate numbers
    (up to MAX_CANDIDATES), never a picked replacement.
    """
    flags: list[dict] = []
    for entry in watch:
        want = _canon(fold_digits(entry.value))
        markers = [normalize(m) for m in entry.markers if normalize(m)]
        page = entry.url.rstrip("/")
        value_seen = False
        candidates: list[str] = []
        for it in items:
            if (getattr(it, "url", "") or "").rstrip("/") != page:
                continue
            text = getattr(it, "content", "") or ""
            body = normalize(text)
            if not all(m in body for m in markers):   # substring: Arabic prefixes (ال، ل، و) glue to words
                continue
            found = _numbers(text)
            if want in found:
                value_seen = True
            if found:
                candidates = found
        if not value_seen and candidates:
            flags.append({"figure": entry.figure, "old": entry.value,
                          "new": candidates[:MAX_CANDIDATES], "source_url": entry.url})
    return flags
