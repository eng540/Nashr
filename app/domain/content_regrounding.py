"""Re-ground published-bank artifact claims against owner-named official sources.

Design: docs/design/content-regrounding-sync-ux.md. Pure, deterministic, no I/O,
no AI, no cost. Reuses claim_grounding's normalisation and match tiers; it does
not fork that logic.

What it does (and only this):
- picks claim candidates out of artifact text: segments carrying a digit
  (Latin or Arabic-Indic) or a code-clause marker (كود، اشتراطات، SBC، بند،
  مادة، فقرة). Plain prose is not a claim candidate.
- matches each candidate against the text of one or more official sources via
  SourceIndex.match_tier: exact, skeleton or words (weakest last), and records
  which source matched.
- returns verdicts: grounded (exact), grounded_weak (skeleton/words),
  ungrounded (absent from every named source), unverifiable (candidate too
  short to check). When no usable source text exists, every verdict is
  unchecked. This checker only flags; it never edits content, never changes
  editorial status and never invents a source.

Limits, honestly: lexical matching cannot prove a claim true; a real number
quoted out of context still needs the owner's eye. Garbled PDF text yields
ungrounded/unchecked, evidence rather than proof.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.domain.claim_grounding import MIN_QUOTE_CHARS, SourceIndex, normalize

CHECKER_VERSION = "content-regrounding-v1"

# claim_grounding.normalize keeps Arabic-Indic and Latin digits distinct (NFKC
# does not fold them). Audit figures are Latin; official Saudi texts often use
# Arabic-Indic. Fold both digit families to Latin here, locally, without
# touching claim_grounding: indexes are built through build_index and claims
# through the same fold, so matching stays symmetric.
_DIGIT_FOLD = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def fold_digits(text: str) -> str:
    return (text or "").translate(_DIGIT_FOLD)


def build_index(source_text: str) -> SourceIndex:
    """The only way this module builds a SourceIndex: digits folded first."""
    return SourceIndex(fold_digits(source_text))

GROUNDED = "grounded"
GROUNDED_WEAK = "grounded_weak"
UNGROUNDED = "ungrounded"
UNVERIFIABLE = "unverifiable"
UNCHECKED = "unchecked"
NO_CLAIMS = "no_claims"

MAX_CANDIDATES_PER_ARTIFACT = 50
MAX_CANDIDATE_CHARS = 500

_TIER_RANK = {None: 0, "words": 1, "skeleton": 2, "exact": 3}

# Digits: Latin or Arabic-Indic. Clause markers: Saudi building code references.
_DIGIT = re.compile(r"[0-9٠-٩۰-۹]")  # Latin, Arabic-Indic and Extended Arabic-Indic (Persian)
_CLAUSE_MARKER = re.compile(r"(كود|اشتراطات|اشتراط|SBC|بند|الماده|المادة|الفقره|الفقرة)")
_SEGMENT_SPLIT = re.compile(r"[\n.!?؟؛]+")


@dataclass(frozen=True)
class ClaimVerdict:
    claim: str
    verdict: str
    match_tier: str | None = None
    source_id: str | None = None
    reason: str = ""


def extract_claim_candidates(
    content: str,
    *,
    max_candidates: int = MAX_CANDIDATES_PER_ARTIFACT,
) -> list[str]:
    """Return the claim-bearing segments of an artifact's text, in order, deduplicated.

    A segment is a candidate when it carries a digit or a code-clause marker.
    Segments longer than MAX_CANDIDATE_CHARS are kept whole (a long segment
    simply will not exact-match; the words tier still applies). Empty input
    yields an empty list, which callers report as NO_CLAIMS.
    """
    seen: set[str] = set()
    out: list[str] = []
    for segment in _SEGMENT_SPLIT.split(content or ""):
        segment = segment.strip()
        norm = normalize(segment)
        if len(norm) < MIN_QUOTE_CHARS:
            continue
        if not (_DIGIT.search(segment) or _CLAUSE_MARKER.search(segment)):
            continue
        if norm in seen:
            continue
        seen.add(norm)
        out.append(segment[:MAX_CANDIDATE_CHARS])
        if len(out) >= max_candidates:
            break
    return out


def reground_claim(claim: str, sources: dict[str, SourceIndex]) -> ClaimVerdict:
    """Grade one claim against every named source; the strongest tier across sources wins."""
    norm = normalize(fold_digits(claim))
    if len(norm) < MIN_QUOTE_CHARS:
        return ClaimVerdict(claim, UNVERIFIABLE, reason="candidate_too_short")
    best_tier: str | None = None
    best_source: str | None = None
    for source_id, index in sources.items():
        tier = index.match_tier(norm)
        if _TIER_RANK[tier] > _TIER_RANK[best_tier]:
            best_tier, best_source = tier, source_id
        if tier == "exact":
            break
    if best_tier is None:
        return ClaimVerdict(claim, UNGROUNDED, reason="claim_not_in_any_named_source")
    verdict = GROUNDED if best_tier == "exact" else GROUNDED_WEAK
    return ClaimVerdict(claim, verdict, match_tier=best_tier, source_id=best_source)


def reground_claims(claims: list[str], sources: dict[str, SourceIndex]) -> list[ClaimVerdict]:
    return [reground_claim(c, sources) for c in claims]


def artifact_grounding_payload(
    content: str,
    sources: dict[str, str],
    *,
    checked_at: str,
) -> dict:
    """Build the metadata["grounding"] payload for one artifact.

    ``sources`` maps a source registration id to its fetched official text.
    The overall verdict: unchecked when no usable source text, no_claims when
    nothing in the artifact is claim-shaped, ungrounded when any claim fails,
    else unverifiable if any candidate is unverifiable, else grounded_weak if
    any match is weak, else grounded. ``checked_at`` is injected; the domain
    layer keeps no clock.
    """
    usable = {sid: build_index(text) for sid, text in sources.items() if normalize(text)}
    source_refs = [
        {"id": sid, "sha256": hashlib.sha256(fold_digits(text).encode("utf-8")).hexdigest()[:16]}
        for sid, text in sources.items()
        if normalize(text)
    ]
    claims = extract_claim_candidates(content)
    if not usable:
        verdicts = [ClaimVerdict(c, UNCHECKED, reason="no_usable_source_text") for c in claims]
        overall = UNCHECKED
    elif not claims:
        verdicts = []
        overall = NO_CLAIMS
    else:
        verdicts = reground_claims(claims, usable)
        kinds = {v.verdict for v in verdicts}
        if UNGROUNDED in kinds:
            overall = UNGROUNDED
        elif UNVERIFIABLE in kinds:
            overall = UNVERIFIABLE
        elif GROUNDED_WEAK in kinds:
            overall = GROUNDED_WEAK
        else:
            overall = GROUNDED
    counts: dict[str, int] = {}
    for v in verdicts:
        counts[v.verdict] = counts.get(v.verdict, 0) + 1
    return {
        "checker_version": CHECKER_VERSION,
        "checked_at": checked_at,
        "verdict": overall,
        # the source set this verdict was checked against: partial loss of
        # sources later must preserve this verdict, not silently re-check on less
        "sources": source_refs,
        "counts": counts,
        "claims": [
            {
                "claim": v.claim,
                "verdict": v.verdict,
                "match_tier": v.match_tier,
                "source_registration_id": v.source_id,
                "reason": v.reason,
            }
            for v in verdicts
        ],
    }
