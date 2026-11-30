"""Pure, deterministic grounding check for model-extracted knowledge cards.

What it checks (and only this):
- ``source_quote`` / ``original_text`` occurs in the source text after Arabic
  normalisation (diacritics, tatweel, alef/ya/ta-marbuta variants, bidi and
  zero-width marks removed). A character-reversed copy of the source is also
  tried, because pypdf can return Arabic in visual (reversed) order.
- every listed entity occurs in the source (cards only; ``ground_ideas`` has no
  entity field and does not check entities).
- the claim/content shares at least one meaningful word with the quote.

Limits: it is lexical. It cannot prove a claim true, detect a paraphrase that
reuses source words, or verify a quote shorter than ``MIN_QUOTE_CHARS`` (short
verses and proverbs are reported ``unverifiable``, not rejected). PDF text
extraction can break Arabic ligatures, so a failed match is evidence, not proof;
use :func:`apply_policy`, which flags instead of dropping unless rejections are few.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from dataclasses import dataclass, field

MIN_QUOTE_CHARS = 12
MAX_DROP_SHARE = 0.5

GROUNDED = "grounded"
UNGROUNDED = "ungrounded"
UNVERIFIABLE = "unverifiable"

_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_SPACES = re.compile(r"\s+")
_PUNCT = re.compile(r"[\"'\u201c\u201d\u2018\u2019\u00ab\u00bb.,;:!?()\[\]\u060c\u061b\u061f-]")
_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})


@lru_cache(maxsize=64)
def normalize(text: str) -> str:
    """Normalize Arabic and Latin text for tolerant substring comparison."""
    value = unicodedata.normalize("NFKC", text or "")
    value = _INVISIBLE.sub("", value)
    value = _DIACRITICS.sub("", value).translate(_ALEF).casefold()
    value = _PUNCT.sub(" ", value)
    return _SPACES.sub(" ", value).strip()


def _words(text: str) -> set[str]:
    return {w for w in normalize(text).split() if len(w) >= 3}


@dataclass(frozen=True)
class GroundingResult:
    status: str
    reasons: tuple[str, ...] = field(default_factory=tuple)
    match: str | None = None  # "exact", "skeleton" or "words" when a quote matched

    @property
    def grounded(self) -> bool:
        return self.status == GROUNDED


_SKELETON_DROP = re.compile("[\\s\u0627\u0644]")  # spaces, alef, lam: where PDF ligature/space breaks happen
MIN_SKELETON_CHARS = 20
WORD_OVERLAP_MIN = 0.85


@lru_cache(maxsize=64)
def _skeleton(text: str) -> str:
    return _SKELETON_DROP.sub("", text)


def _in_source(quote: str, source: str, source_reversed: str) -> bool:
    return quote in source or quote in source_reversed or quote[::-1] in source


@lru_cache(maxsize=16)
def _word_set(text: str) -> frozenset:
    return frozenset(text.split())


def match_tier(quote: str, source: str, source_reversed: str, source_words: set[str] | None = None) -> str | None:
    """Return "exact", "skeleton", "words" or None. Weaker tiers tolerate broken PDF Arabic text.

    exact: normalised substring (or its reverse). skeleton: same after dropping spaces, alef and lam
    (lam-alef ligatures and word breaks are what PDF extraction damages), quote of at least
    MIN_SKELETON_CHARS. words: at least WORD_OVERLAP_MIN of the quote's words (3+ letters) occur in
    the source in any order, for visual-order or scrambled text. Each weaker tier is weaker evidence.
    """
    if _in_source(quote, source, source_reversed):
        return "exact"
    qs = _skeleton(quote)
    if len(qs) >= MIN_SKELETON_CHARS:
        ss = _skeleton(source)
        if qs in ss or qs in ss[::-1] or qs[::-1] in ss:
            return "skeleton"
    words = [w for w in quote.split() if len(w) >= 3]
    if len(words) >= 4:
        pool = source_words if source_words is not None else _word_set(source)
        if sum(1 for w in words if w in pool) / len(words) >= WORD_OVERLAP_MIN:
            return "words"
    return None


def check_card(source_text: str, card: dict) -> GroundingResult:
    source = normalize(source_text)
    reversed_source = source[::-1]
    reasons: list[str] = []
    match = None
    quote = normalize(str(card.get("source_quote") or ""))
    claim = str(card.get("claim") or "")
    if not normalize(claim):
        reasons.append("empty_claim")
    status = GROUNDED
    if len(quote) < MIN_QUOTE_CHARS:
        status = UNVERIFIABLE
        reasons.append("missing_or_short_quote")
    elif (match := match_tier(quote, source, reversed_source)) is None:
        status = UNGROUNDED
        reasons.append("quote_not_in_source")
    elif claim and not (_words(claim) & _words(quote)):
        status = UNGROUNDED
        reasons.append("claim_shares_no_word_with_quote")
    for entity in card.get("entities") or []:
        norm = normalize(str(entity))
        if norm and not _in_source(norm, source, reversed_source):
            status = UNGROUNDED
            reasons.append(f"entity_not_in_source:{entity}")
    if "empty_claim" in reasons and status == GROUNDED:
        status = UNGROUNDED
    return GroundingResult(status, tuple(reasons), match if status == GROUNDED else None)


@dataclass(frozen=True)
class GroundingReport:
    """Outcome of grading a batch; ``checked`` is False when no source text was usable."""

    checked: bool
    total: int
    grounded: int = 0
    ungrounded: int = 0
    unverifiable: int = 0
    dropped: int = 0
    mode: str = "none"  # "dropped", "flagged_only", "unchecked"
    reason: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def grade_ideas(source_text: str, ideas: list) -> list[GroundingResult]:
    """Grade ExtractedIdea-like objects by ``original_text`` against content/title."""
    out = []
    for idea in ideas:
        card = {
            "claim": f"{getattr(idea, 'title', '')} {getattr(idea, 'content', '')}",
            "source_quote": getattr(idea, "original_text", None),
        }
        out.append(check_card(source_text, card))
    return out


def apply_policy(ideas: list, results: list[GroundingResult]) -> tuple[list[int], GroundingReport]:
    """Decide which idea indexes to keep. Default is FLAG, not drop.

    Ungrounded ideas are dropped only when they are a small minority. If more
    than ``MAX_DROP_SHARE`` of the ideas fail (or nothing would be kept) the
    check itself is suspect (broken PDF text), so every idea is kept and marked.
    Unverifiable ideas (no or short quote) are always kept and flagged.
    """
    total = len(ideas)
    ungrounded = [i for i, r in enumerate(results) if r.status == UNGROUNDED]
    unverifiable = sum(1 for r in results if r.status == UNVERIFIABLE)
    grounded = sum(1 for r in results if r.status == GROUNDED)
    if total and (len(ungrounded) / total > MAX_DROP_SHARE or len(ungrounded) == total):
        report = GroundingReport(True, total, grounded, len(ungrounded), unverifiable, 0, "flagged_only",
                                 "rejection_share_above_threshold")
        return list(range(total)), report
    drop = set(ungrounded)
    keep = [i for i in range(total) if i not in drop]
    return keep, GroundingReport(True, total, grounded, len(ungrounded), unverifiable, len(drop), "dropped")
