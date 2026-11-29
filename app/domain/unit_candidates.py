"""Stored source items -> knowledge units -> typed review candidates (pure logic, no I/O).

Everything produced here is a CANDIDATE for human review: nothing is merged, published
or asserted as fact. Duplicate/contradiction/extension semantics are exactly those of
knowledge_model.classify_pair (unchanged), except that a classify_pair 'duplicates' whose
negation polarity differs is reported as 'polarity_conflict' (never as a duplicate). "possibly_related" is a separate, review-only,
configurable tier for pairs below classify_pair's topic threshold; its default is a
placeholder, not a tuned or validated value.
"""
import re
from dataclasses import dataclass

from app.domain.discovery import Unit
from app.domain.knowledge_model import classify_pair, normalize

HEURISTIC_VERSION = "unit-candidates-v1"
DEFAULT_RELATED_THRESHOLD = 0.3   # placeholder, unvalidated; no labelled corpus exists yet
MIN_UNIT_CHARS = 25
MAX_UNIT_CHARS = 600
MAX_UNITS = 600                   # pairwise work is O(n^2): bounded, truncation is reported
_SPLIT = re.compile(r"(?<=[.؟?!۔])\s+|\n+")


# Token-level negation cues (after knowledge_model.normalize). Deliberately narrower than
# knowledge_model._negated, which substring-matches "لا " and so also fires inside words like
# "قليلا"/"مثلا". Unvalidated Arabic heuristic: "غير" also marks non-negating adjectives
# ("غير مباشر"), so a polarity_conflict can be a false alarm. It is review-only either way.
_NEG_TOKENS = frozenset({"لا", "ليس", "ليست", "لم", "لن", "غير", "not", "no", "never"})


def _polarity(text: str) -> bool:
    return any(t in _NEG_TOKENS for t in normalize(text).split())


@dataclass(frozen=True)
class StoredItem:
    item_id: str
    registration_id: str
    content: str
    content_sha256: str
    missing_upstream: bool = False


@dataclass(frozen=True)
class UnitProvenance:
    unit_id: str
    item_id: str
    registration_id: str
    content_sha256: str
    index: int


def build_units(items: list[StoredItem]) -> tuple[list[Unit], dict[str, UnitProvenance]]:
    """Split each live item into sentence units. kind is 'question' for a question mark,
    otherwise 'statement' (not 'fact': nothing here verifies truth). Items marked
    missing_upstream are skipped. Unit ids are '<item_id>:<index>', stable for fixed content."""
    units, prov = [], {}
    for it in sorted(items, key=lambda i: i.item_id):
        if it.missing_upstream:
            continue
        idx = 0
        for s in _SPLIT.split(it.content or ""):
            s = s.strip()
            if not (MIN_UNIT_CHARS <= len(s) <= MAX_UNIT_CHARS):
                continue
            uid = f"{it.item_id}:{idx}"
            kind = "question" if s.endswith(("؟", "?")) else "statement"
            units.append(Unit(id=uid, kind=kind, text=s, source_id=it.registration_id))
            prov[uid] = UnitProvenance(uid, it.item_id, it.registration_id, it.content_sha256, idx)
            idx += 1
    return units, prov


def find_candidates(units: list[Unit], prov: dict[str, UnitProvenance], *,
                    related_threshold: float = DEFAULT_RELATED_THRESHOLD,
                    cross_item_only: bool = True) -> dict:
    truncated = len(units) > MAX_UNITS
    units = units[:MAX_UNITS]
    sets = [set(normalize(u.text).split()) for u in units]
    out = []
    for i in range(len(units)):
        for j in range(i + 1, len(units)):
            a, b = units[i], units[j]
            if cross_item_only and prov[a.id].item_id == prov[b.id].item_id:
                continue
            sa, sb = sets[i], sets[j]
            if not sa or not sb:
                continue
            s = len(sa & sb) / len(sa | sb)
            if s < min(related_threshold, 0.5):
                continue  # below every tier (classify_pair needs >= 0.5)
            rel = classify_pair(a.text, b.text)
            if rel == "duplicates" and _polarity(a.text) != _polarity(b.text):
                # near-identical wording with opposite negation: classify_pair checks the >=0.9
                # duplicate rule before polarity, so quarantine it instead of calling it a duplicate
                rel = "polarity_conflict"
            kind = rel or ("possibly_related" if s >= related_threshold else None)
            if kind is None:
                continue
            out.append({"kind": kind, "similarity": round(s, 3), "review_only": True,
                        "evidence": [_ev(prov[a.id], a.text), _ev(prov[b.id], b.text)]})
    out.sort(key=lambda c: (-c["similarity"], c["evidence"][0]["unit_id"], c["evidence"][1]["unit_id"]))
    return {"heuristic_version": HEURISTIC_VERSION, "related_threshold": related_threshold,
            "unit_count": len(units), "truncated": truncated, "candidates": out}


def _ev(p: UnitProvenance, text: str) -> dict:
    return {"unit_id": p.unit_id, "item_id": p.item_id, "registration_id": p.registration_id,
            "content_sha256": p.content_sha256, "unit_index": p.index, "text": text}
