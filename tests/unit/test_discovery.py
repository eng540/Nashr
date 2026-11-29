from app.domain.discovery import Unit, recurring_questions, knowledge_gaps, single_source_claims, discover

U = [
    Unit("q1", "question", "كيف احسب كمية حديد التسليح للسقف", "s1"),
    Unit("q2", "question", "كيف احسب كمية حديد التسليح في السقف", "s2"),
    Unit("q3", "question", "ما هو عمر الخرسانة الافتراضي", "s1"),
    Unit("f1", "fact", "الخرسانة المسلحة تحتاج معالجة بالماء سبعة ايام", "s1"),
    Unit("f2", "fact", "الخرسانة المسلحة تحتاج معالجة بالماء سبعة ايام", "s2"),
    Unit("f3", "fact", "الاسمنت البورتلاندي ينتج من الحجر الجيري", "s1"),
]


def test_recurring_question_across_sources_with_evidence():
    r = recurring_questions(U)
    assert len(r) == 1 and r[0].evidence == ("q1", "q2")


def test_gap_is_unanswered_question_only():
    g = knowledge_gaps(U, {("f1", "q1"), ("f1", "q2")})
    assert [f.evidence for f in g] == [("q3",)]


def test_single_source_claim_flagged_corroborated_not():
    s = {f.evidence[0] for f in single_source_claims(U)}
    assert s == {"f3"}


def test_every_finding_has_evidence():
    assert all(f.evidence for f in discover(U))
