import pytest

from app.domain.novelty import (
    DIMENSIONS,
    NOVELTY_SCHEMA_VERSION,
    NoveltyVerdict,
    assess_novelty,
)

BASE = (
    "كيف تتحقق من جودة الخرسانة قبل الصب؟ تأكد من درجة الحرارة ولا تصب في الظهيرة. "
    "الكود السعودي SBC 304 يشترط المعالجة 7 أيام. راجع المقاول قبل دفع الدفعة."
)
DUPLICATE = BASE
SAME_TOPIC_OTHER_ANGLE = (
    "من يتحمل تكلفة إعادة الصب إذا فشلت الخرسانة؟ الصب في الحر يرفع درجة حرارة الخرسانة "
    "والمعالجة الضعيفة تهدر مقاومة الخرسانة. وثّق مسؤولية المقاول في عقد الصب قبل صب الخرسانة "
    "وارفض أي صب بلا خطة معالجة مكتوبة."
)
DIFFERENT_TOPIC = (
    "ما الفرق بين حديد التسليح 40 و 60؟ السماكة الأكبر لا تعني قوة أعلى. "
    "اطلب شهادة المنشأ وراجع رقم الدرجة المطبوع على السيخ."
)


def test_five_dimensions_are_reported():
    verdict = assess_novelty(DIFFERENT_TOPIC, [("a1", BASE)])
    assert list(verdict.scores) == list(DIMENSIONS)
    assert all(0.0 <= v <= 1.0 for v in verdict.scores.values())


def test_identical_text_is_blocking_duplicate():
    verdict = assess_novelty(DUPLICATE, [("a1", BASE), ("a2", DIFFERENT_TOPIC)])
    assert verdict.verdict == "DUPLICATE"
    assert verdict.blocking is True
    assert verdict.nearest_id == "a1"
    assert verdict.scores["topic"] >= 0.9 and verdict.scores["question"] >= 0.9


def test_different_topic_is_novel():
    verdict = assess_novelty(DIFFERENT_TOPIC, [("a1", BASE)])
    assert verdict.verdict == "NOVEL"
    assert verdict.blocking is False


def test_same_topic_different_angle_is_rework_not_blocking():
    verdict = assess_novelty(SAME_TOPIC_OTHER_ANGLE, [("a1", BASE)])
    assert verdict.verdict in {"REWORK", "EXTENDS"}
    assert verdict.blocking is False
    assert verdict.nearest_id == "a1"


def test_subset_text_is_extends():
    subset = "تأكد من درجة الحرارة ولا تصب في الظهيرة. الكود السعودي SBC 304 يشترط المعالجة 7 أيام."
    verdict = assess_novelty(subset, [("a1", BASE)])
    assert verdict.verdict in {"EXTENDS", "REWORK", "DUPLICATE"}
    assert verdict.nearest_id == "a1"


def test_empty_corpus_is_novel_with_no_nearest():
    verdict = assess_novelty(BASE, [])
    assert verdict.verdict == "NOVEL"
    assert verdict.nearest_id is None


def test_empty_candidate_raises():
    with pytest.raises(ValueError):
        assess_novelty("   ", [("a1", BASE)])


def test_blank_corpus_entries_are_skipped():
    verdict = assess_novelty(BASE, [("a1", "   "), ("a2", None)])
    assert verdict.verdict == "NOVEL"
    assert verdict.nearest_id is None


def test_verdict_metadata_shape():
    verdict = assess_novelty(BASE, [("a1", BASE)])
    meta = verdict.to_metadata("2026-12-08T21:00:00+00:00")
    assert meta["schema_version"] == NOVELTY_SCHEMA_VERSION
    assert meta["verdict"] == "DUPLICATE"
    assert meta["nearest_id"] == "a1"
    assert meta["blocking"] is True
    assert meta["assessed_at"] == "2026-12-08T21:00:00+00:00"
    assert set(meta["scores"]) == set(DIMENSIONS)


def test_nearest_is_highest_topic_similarity():
    near = BASE.replace("7 أيام", "سبعة أيام")
    verdict = assess_novelty(near, [("far", DIFFERENT_TOPIC), ("near", BASE)])
    assert verdict.nearest_id == "near"


def test_verdicts_are_frozen():
    verdict = assess_novelty(BASE, [])
    with pytest.raises(Exception):
        verdict.verdict = "REWORK"  # type: ignore[misc]
    assert isinstance(verdict, NoveltyVerdict)
