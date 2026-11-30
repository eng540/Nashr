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


def normalize(text: str) -> str:
    """Normalize Arabic and Latin text for tolerant substring comparison."""
    value = unicodedata.normalize("NFKC", text or "")
    value = _INVISIBLE.sub("", value)
    value = _DIACRITICS.sub("", value).translate(_ALEF).casefold()
    value = _PUNCT.sub(" ", value)
    return _SPACES.sub(" ", value).strip()


@dataclass(frozen=True)
class GroundingResult:
    status: str
    reasons: tuple[str, ...] = field(default_factory=tuple)
    match: str | None = None  # "exact", "skeleton" or "words" when a quote matched

    @property
    def grounded(self) -> bool:
        return self.status == GROUNDED

    @property
    def label(self) -> str:
        """Per-idea flag: grounded_exact, grounded_weak (skeleton/words tier), ungrounded, unverifiable."""
        if self.status == GROUNDED:
            return "grounded_exact" if self.match == "exact" else "grounded_weak"
        return self.status


_SKELETON_DROP = re.compile("[\\s\u0627\u0644]")  # spaces, alef, lam: where PDF ligature/space breaks happen
MIN_SKELETON_CHARS = 20
WORD_OVERLAP_MIN = 0.85
WORD_WINDOW_FACTOR = 2  # matched words must fall inside a window of this many times the quote's word count
_PREFIXES = ("وال", "بال", "لل", "ال", "و", "ب", "ل")


def stem(word: str) -> str:
    """Strip up to two common Arabic prefixes (al-, wa-, bi-, li-) while keeping 3+ letters."""
    for _ in range(2):
        for prefix in _PREFIXES:
            if word.startswith(prefix) and len(word) - len(prefix) >= 3:
                word = word[len(prefix):]
                break
        else:
            break
    return word


def _words(text: str) -> set[str]:
    return {stem(w) for w in normalize(text).split() if len(w) >= 3}


class SourceIndex:
    """Per-run view of one source text. Build once per batch; nothing is cached globally."""

    def __init__(self, source_text: str) -> None:
        self.text = normalize(source_text)
        self.reversed = self.text[::-1]
        self._skeleton: str | None = None
        self._positions: dict[str, list[int]] | None = None

    @property
    def skeleton(self) -> str:
        if self._skeleton is None:
            self._skeleton = _SKELETON_DROP.sub("", self.text)
        return self._skeleton

    @property
    def positions(self) -> dict[str, list[int]]:
        if self._positions is None:
            pos: dict[str, list[int]] = {}
            for i, w in enumerate(self.text.split()):
                pos.setdefault(stem(w), []).append(i)
            self._positions = pos
        return self._positions

    def contains(self, quote: str) -> bool:
        return quote in self.text or quote in self.reversed or quote[::-1] in self.text

    def match_tier(self, quote: str) -> str | None:
        """Return "exact", "skeleton", "words" or None. Weaker tiers tolerate broken PDF Arabic.

        exact: normalised substring (or its reverse). skeleton: same after dropping spaces, alef and
        lam, quote of at least MIN_SKELETON_CHARS. words: at least WORD_OVERLAP_MIN of the quote's
        words (3+ letters, prefix-stripped) occur inside one window of the source no longer than
        WORD_WINDOW_FACTOR times the quote's word count, in any order. Skeleton and words are weak evidence.
        """
        if self.contains(quote):
            return "exact"
        qs = _SKELETON_DROP.sub("", quote)
        if len(qs) >= MIN_SKELETON_CHARS and (qs in self.skeleton or qs in self.skeleton[::-1] or qs[::-1] in self.skeleton):
            return "skeleton"
        words = [stem(w) for w in quote.split() if len(w) >= 3]
        if len(words) >= 4 and self._words_in_window(words):
            return "words"
        return None

    def _words_in_window(self, words: list[str]) -> bool:
        need = -(-len(words) * 85 // 100)  # ceil(0.85 * n) without float drift
        window = len(words) * WORD_WINDOW_FACTOR
        wset = set(words)
        events = sorted((p, w) for w in wset for p in self.positions.get(w, ()))
        if len({w for _, w in events}) < need:
            return False
        counts: dict[str, int] = {}
        lo = 0
        for hi, (p, w) in enumerate(events):
            counts[w] = counts.get(w, 0) + 1
            while p - events[lo][0] >= window:
                lw = events[lo][1]
                counts[lw] -= 1
                if not counts[lw]:
                    del counts[lw]
                lo += 1
            if len(counts) >= need:
                return True
        return False


@dataclass(frozen=True)
class GroundingResult:
    status: str
    reasons: tuple[str, ...] = field(default_factory=tuple)
    match: str | None = None  # "exact", "skeleton" or "words" when a quote matched

    @property
    def grounded(self) -> bool:
        return self.status == GROUNDED

    @property
    def label(self) -> str:
        """Per-idea flag: grounded_exact, grounded_weak (skeleton/words tier), ungrounded, unverifiable."""
        if self.status == GROUNDED:
            return "grounded_exact" if self.match == "exact" else "grounded_weak"
        return self.status


_SKELETON_DROP = re.compile("[\\s\u0627\u0644]")  # spaces, alef, lam: where PDF ligature/space breaks happen
MIN_SKELETON_CHARS = 20
WORD_OVERLAP_MIN = 0.85


def _skeleton(text: str) -> str:
    return _SKELETON_DROP.sub("", text)


def _in_source(quote: str, source: str, source_reversed: str) -> bool:
    return quote in source or quote in source_reversed or quote[::-1] in source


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


def check_card(source_text: "str | SourceIndex", card: dict) -> GroundingResult:
    index = source_text if isinstance(source_text, SourceIndex) else SourceIndex(source_text)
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
    elif (match := index.match_tier(quote)) is None:
        status = UNGROUNDED
        reasons.append("quote_not_in_source")
    elif claim and not (_words(claim) & _words(quote)):
        status = UNGROUNDED
        reasons.append("claim_shares_no_word_with_quote")
    for entity in card.get("entities") or []:
        norm = normalize(str(entity))
        if norm and not index.contains(norm):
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
    index = SourceIndex(source_text)
    out = []
    for idea in ideas:
        card = {
            "claim": f"{getattr(idea, 'title', '')} {getattr(idea, 'content', '')}",
            "source_quote": getattr(idea, "original_text", None),
        }
        out.append(check_card(index, card))
    return out


def apply_policy(ideas: list, results: list[GroundingResult]) -> tuple[list[int], GroundingReport]:
    """Decide which idea indexes to keep. Default is FLAG, not drop.

    Ungrounded ideas are dropped only when they are a small minority. If more
    than ``MAX_DROP_SHARE`` of the ideas fail (or nothing would be kept) the
    check itself is suspect (broken PDF text), so every idea is kept and marked.
    Unverifiable ideas (no or short quote) are always kept and flagged.

    Edge rule: the share test is strictly greater than 50%. Exactly half failing (2 of 4) still
    drops the failing ideas; 3 of 5 (60%) or all of them keeps everything flagged.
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
