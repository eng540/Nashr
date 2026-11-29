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
MAX_PAIRS_EXAMINED = 60_000        # deterministic work budget (about 2 s worst case)
MAX_CANDIDATES = 100              # response size bound; highest similarity first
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
                    cross_item_only: bool = True,
                    max_candidates: int = MAX_CANDIDATES,
                    max_pairs: int = MAX_PAIRS_EXAMINED) -> dict:
    """Bounded: at most MAX_UNITS units, `max_pairs` pairs examined, `max_candidates` returned
    (highest similarity first). Every limit that bites is reported in `limits`/`coverage`."""
    units_total = len(units)
    units = units[:MAX_UNITS]
    sets = [set(normalize(u.text).split()) for u in units]
    floor = min(related_threshold, 0.5)
    found, examined, pairs_cap_hit = [], 0, False
    compared_items: set[str] = set()
    for i in range(len(units)):
        for j in range(i + 1, len(units)):
            a, b = units[i], units[j]
            if cross_item_only and prov[a.id].item_id == prov[b.id].item_id:
                continue
            if examined >= max_pairs:
                pairs_cap_hit = True
                break
            examined += 1
            compared_items.add(prov[a.id].item_id); compared_items.add(prov[b.id].item_id)
            sa, sb = sets[i], sets[j]
            if not sa or not sb:
                continue
            s = len(sa & sb) / len(sa | sb)
            if s < floor:
                continue  # below every tier (classify_pair needs >= 0.5)
            rel = classify_pair(a.text, b.text) if s >= 0.5 else None  # below 0.5 classify_pair is always None
            if rel == "duplicates" and _polarity(a.text) != _polarity(b.text):
                # classify_pair checks the >=0.9 duplicate rule before polarity: quarantine instead
                rel = "polarity_conflict"
            kind = rel or ("possibly_related" if s >= related_threshold else None)
            if kind is not None:
                found.append((s, kind, i, j))
        if pairs_cap_hit:
            break
    found.sort(key=lambda t: (-t[0], units[t[2]].id, units[t[3]].id))
    out = [{"kind": k, "similarity": round(s, 3), "review_only": True,
            "evidence": [_ev(prov[units[i].id], units[i].text), _ev(prov[units[j].id], units[j].text)]}
           for s, k, i, j in found[:max_candidates]]
    per_item = {}
    for u in units:
        per_item[prov[u.id].item_id] = per_item.get(prov[u.id].item_id, 0) + 1
    n = len(units)
    eligible = n * (n - 1) // 2 - (sum(c * (c - 1) // 2 for c in per_item.values()) if cross_item_only else 0)
    return {"heuristic_version": HEURISTIC_VERSION, "related_threshold": related_threshold,
            "unit_count": len(units), "truncated": bool(
                units_total > MAX_UNITS or pairs_cap_hit or len(found) > max_candidates),
            "limits": {"units_capped": units_total > MAX_UNITS, "pairs_capped": pairs_cap_hit,
                       "candidates_capped": len(found) > max_candidates,
                       "max_units": MAX_UNITS, "max_pairs": max_pairs, "max_candidates": max_candidates},
            "coverage": {
                "note": "candidates_found counts only pairs actually examined, not all possible pairs",
                "units_total": units_total, "units_used": len(units),
                "items_with_units": len({p.item_id for p in prov.values()}),
                "items_with_units_used": len(per_item), "items_compared": len(compared_items),
                "pairs_eligible": eligible, "pairs_examined": examined, "candidates_found": len(found)},
            "candidates": out}


def _ev(p: UnitProvenance, text: str) -> dict:
    return {"unit_id": p.unit_id, "item_id": p.item_id, "registration_id": p.registration_id,
            "content_sha256": p.content_sha256, "unit_index": p.index, "text": text}
