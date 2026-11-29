"""Discovery engine core (phase 3): finds what deserves research/production
from the knowledge units, with evidence references. Pure logic, no I/O.

Outputs are candidates for human review. Every finding carries the unit ids
that justify it, so nothing is asserted without a traceable source.
"""
from dataclasses import dataclass

from app.domain.knowledge_model import similarity


@dataclass(frozen=True)
class Unit:
    id: str
    kind: str
    text: str
    source_id: str


@dataclass(frozen=True)
class Finding:
    category: str          # recurring_question | knowledge_gap | contradiction_to_resolve | single_source_claim
    summary: str
    evidence: tuple[str, ...]   # unit ids


def recurring_questions(units: list[Unit], threshold: float = 0.5, min_count: int = 2) -> list[Finding]:
    qs = [u for u in units if u.kind == "question"]
    seen, out = set(), []
    for a in qs:
        if a.id in seen:
            continue
        group = [a] + [b for b in qs if b.id != a.id and b.id not in seen and similarity(a.text, b.text) >= threshold]
        if len({u.source_id for u in group}) >= min_count or len(group) >= min_count:
            seen.update(u.id for u in group)
            out.append(Finding("recurring_question", a.text, tuple(sorted(u.id for u in group))))
    return out


def knowledge_gaps(units: list[Unit], answered_pairs: set[tuple[str, str]]) -> list[Finding]:
    """A question no unit answers is a gap. answered_pairs holds (answer_id, question_id)."""
    answered = {q for _, q in answered_pairs}
    return [Finding("knowledge_gap", u.text, (u.id,)) for u in units
            if u.kind == "question" and u.id not in answered]


def single_source_claims(units: list[Unit], claim_kinds=("fact", "argument")) -> list[Finding]:
    """Claims resting on one source only: worth external corroboration."""
    return [Finding("single_source_claim", u.text, (u.id,)) for u in units
            if u.kind in claim_kinds
            and not any(o.id != u.id and o.source_id != u.source_id and similarity(u.text, o.text) >= 0.5
                        for o in units)]


def discover(units: list[Unit], answered_pairs=frozenset()) -> list[Finding]:
    return recurring_questions(units) + knowledge_gaps(units, set(answered_pairs)) + single_source_claims(units)
