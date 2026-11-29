"""Extensible knowledge model (phase 2): open unit-type registry, relations,
duplicate detection. Pure logic, no I/O.

Unit types are registered data, not a closed enum: new types (problems,
solutions, cases, hypotheses, knowledge gaps...) are added with register(),
no rebuild. The seven base types are only the phase-1 defaults.
"""
import re
import unicodedata
from dataclasses import dataclass

BASE_TYPES = ("fact", "concept", "argument", "evidence", "example", "quote", "question")
RELATION_KINDS = ("supports", "contradicts", "extends", "duplicates", "answers", "derived_from")


class UnitTypeRegistry:
    def __init__(self, base=BASE_TYPES):
        self._types = {t: "base" for t in base}

    def register(self, name: str) -> None:
        n = (name or "").strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", n):
            raise ValueError("unit type must be a lowercase identifier")
        self._types.setdefault(n, "custom")

    def is_valid(self, name: str) -> bool:
        return name in self._types

    def names(self) -> list[str]:
        return sorted(self._types)


@dataclass(frozen=True)
class Relation:
    from_unit: str
    to_unit: str
    kind: str

    def __post_init__(self):
        if self.kind not in RELATION_KINDS:
            raise ValueError(f"unknown relation kind: {self.kind}")
        if self.from_unit == self.to_unit:
            raise ValueError("a unit cannot relate to itself")


_AR_MARKS = re.compile(r"[\u064B-\u0652\u0640]")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = _AR_MARKS.sub("", t)
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def similarity(a: str, b: str) -> float:
    """Jaccard over word 3-shingles-or-words of normalized text, 0..1."""
    sa, sb = set(normalize(a).split()), set(normalize(b).split())
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def find_duplicates(units: dict[str, str], threshold: float = 0.9) -> list[tuple[str, str, float]]:
    ids = sorted(units)
    out = []
    for i, x in enumerate(ids):
        for y in ids[i + 1:]:
            s = similarity(units[x], units[y])
            if s >= threshold:
                out.append((x, y, round(s, 3)))
    return out


_NEGATIONS = ("لا ", "ليس", "غير ", "لم ", "لن ", "not ", "no ", "never ", "n't ")


def _negated(text: str) -> bool:
    t = " " + (text or "").lower() + " "
    return any(" " + n.strip() + " " in t or n in t for n in _NEGATIONS)


def classify_pair(a: str, b: str, topic_threshold: float = 0.5) -> str | None:
    """Heuristic pair relation: duplicates | contradicts | extends | None.

    Contradiction = same topic (high overlap) with opposite negation polarity.
    Extension = one text's words are a strict subset of the other's, so one adds.
    A heuristic candidate generator: results go to human review, never auto-publish.
    """
    s = similarity(a, b)
    if s >= 0.9:
        return "duplicates"
    if s >= topic_threshold and _negated(a) != _negated(b):
        return "contradicts"
    wa, wb = set(normalize(a).split()), set(normalize(b).split())
    if wa and wb and (wa < wb or wb < wa) and s >= topic_threshold:
        return "extends"
    return None
