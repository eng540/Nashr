"""Pure grounding check for model-extracted knowledge cards.

A card is grounded only when its quoted source span is found in the source
text and every entity it lists appears in the source. The check is lexical and
deterministic: it cannot prove a claim is true, only that the card does not
invent text or names that are absent from the source. Cards that fail are
rejected, not repaired.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_SPACES = re.compile(r"\s+")
_PUNCT = re.compile(r"[\"'\u201c\u201d\u2018\u2019\u00ab\u00bb.,;:!?()\[\]\u060c\u061b\u061f-]")
_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})


def normalize(text: str) -> str:
    """Normalize Arabic and Latin text for tolerant substring comparison."""
    value = unicodedata.normalize("NFKC", text or "")
    value = _DIACRITICS.sub("", value).translate(_ALEF).casefold()
    value = _PUNCT.sub(" ", value)
    return _SPACES.sub(" ", value).strip()


@dataclass(frozen=True)
class GroundingResult:
    grounded: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)


def check_card(source_text: str, card: dict) -> GroundingResult:
    source = normalize(source_text)
    reasons: list[str] = []
    quote = normalize(str(card.get("source_quote") or ""))
    if len(quote) < 12:
        reasons.append("missing_or_short_quote")
    elif quote not in source:
        reasons.append("quote_not_in_source")
    if not normalize(str(card.get("claim") or "")):
        reasons.append("empty_claim")
    for entity in card.get("entities") or []:
        norm = normalize(str(entity))
        if norm and norm not in source:
            reasons.append(f"entity_not_in_source:{entity}")
    return GroundingResult(grounded=not reasons, reasons=tuple(reasons))


def split_cards(source_text: str, cards: list[dict]) -> tuple[list[dict], list[tuple[dict, GroundingResult]]]:
    accepted: list[dict] = []
    rejected: list[tuple[dict, GroundingResult]] = []
    for card in cards:
        result = check_card(source_text, card)
        (accepted.append(card) if result.grounded else rejected.append((card, result)))
    return accepted, rejected


def ground_ideas(source_text: str, ideas: list) -> tuple[list, list]:
    """Split ExtractedIdea-like objects by whether ``original_text`` is in the source.

    Ideas with no ``original_text`` are rejected: an extracted material must
    carry the span it came from.
    """
    accepted: list = []
    rejected: list = []
    for idea in ideas:
        card = {"claim": getattr(idea, "content", ""), "source_quote": getattr(idea, "original_text", None)}
        (accepted if check_card(source_text, card).grounded else rejected).append(idea)
    return accepted, rejected
