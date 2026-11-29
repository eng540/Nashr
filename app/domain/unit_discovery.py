"""Stored source items -> review-only discovery findings (pure logic, no I/O).

Wraps discovery.recurring_questions / knowledge_gaps over units built by unit_candidates.build_units.
Every finding is an unverified REVIEW candidate with item-level provenance; nothing is merged,
published or asserted as fact. Questions are NOT concluded to be gaps: there is no answer matcher
(answered_pairs is empty), so the answer was not checked at all, even within the examined subset;
they are reported as "question_needs_answer_review". Single-source claims are not produced: stored units are 'statement', not verified
'fact'/'argument', and that path is O(n^2) similarity.
"""
from app.domain import discovery
from app.domain.unit_candidates import MAX_UNITS, StoredItem, build_units

MAX_QUESTIONS = 300        # recurring_questions is O(q^2): bounded, truncation is reported
MAX_FINDINGS = 100

_NOTE = {"recurring_question": "similar question seen more than once in the examined subset",
         "question_needs_answer_review": "question candidate needing answer review; answer NOT checked (no answer matcher exists)"}
_CATEGORY = {"knowledge_gap": "question_needs_answer_review"}  # no gap conclusion is possible without an answer matcher


def discover_from_items(items: list[StoredItem], *, max_findings: int = MAX_FINDINGS) -> dict:
    units, prov = build_units(items)
    units_total = len(units)
    units = units[:MAX_UNITS]
    questions = [u for u in units if u.kind == "question"]
    questions_capped = len(questions) > MAX_QUESTIONS
    keep = {u.id for u in questions[:MAX_QUESTIONS]}
    scoped = [u for u in units if u.kind != "question" or u.id in keep]
    findings = discovery.recurring_questions(scoped) + discovery.knowledge_gaps(scoped, set())
    out = []
    for f in findings[:max_findings]:
        cat = _CATEGORY.get(f.category, f.category)
        out.append({"category": cat, "summary": f.summary, "review_only": True,
                    "note": _NOTE[cat], "answer_checked": False,
                    "evidence": [{"unit_id": uid, "item_id": prov[uid].item_id,
                                  "registration_id": prov[uid].registration_id,
                                  "content_sha256": prov[uid].content_sha256} for uid in f.evidence]})
    return {"review_only": True,
            "limits": {"units_capped": units_total > MAX_UNITS, "questions_capped": questions_capped,
                       "findings_capped": len(findings) > max_findings,
                       "max_units": MAX_UNITS, "max_questions": MAX_QUESTIONS, "max_findings": max_findings},
            "coverage": {"units_total": units_total, "units_used": len(units),
                         "questions_used": min(len(questions), MAX_QUESTIONS),
                         "findings_found": len(findings)},
            "findings": out}
