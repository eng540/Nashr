import pytest

from app.domain.publisher_identity import (
    DECISION_CRITERION_FIELD,
    ENGINEER_QUESTIONS,
    GOVERNING_PRINCIPLES,
    IDEA_FIELDS_KEY,
    MAX_IDEA_FIELD_CHARS,
    REASON_FIELD,
    default_identity,
    idea_fields_from_metadata,
    validate_idea_fields,
)


def test_identity_covers_the_four_engineer_questions_in_order():
    keys = [key for key, _ in default_identity().engineer_questions]
    assert keys == ["decision", "reason", "mistake_avoided", "question_before_deciding"]


def test_identity_has_principles_and_arabic_questions():
    identity = default_identity()
    assert identity.name == "nashr-engineer-publisher"
    assert len(identity.principles) == len(GOVERNING_PRINCIPLES) >= 4
    for _, question in ENGINEER_QUESTIONS:
        assert question.strip() and any("؟" in question for _ in [0])


def test_validate_idea_fields_accepts_and_strips():
    out = validate_idea_fields("  لأن الموسم بدأ  ", " يقارن العرض بالسعر السائد ")
    assert out == {REASON_FIELD: "لأن الموسم بدأ", DECISION_CRITERION_FIELD: "يقارن العرض بالسعر السائد"}


@pytest.mark.parametrize("reason,criterion", [("", "x"), ("   ", "x"), (None, "x"), ("x", ""), ("x", None), (5, "x")])
def test_validate_idea_fields_rejects_empty_or_nonstring(reason, criterion):
    with pytest.raises(ValueError):
        validate_idea_fields(reason, criterion)


def test_validate_idea_fields_caps_length():
    with pytest.raises(ValueError):
        validate_idea_fields("س" * (MAX_IDEA_FIELD_CHARS + 1), "x")


def test_idea_fields_from_metadata_roundtrip():
    metadata = {IDEA_FIELDS_KEY: {REASON_FIELD: "سبب", DECISION_CRITERION_FIELD: "معيار"}}
    assert idea_fields_from_metadata(metadata) == {REASON_FIELD: "سبب", DECISION_CRITERION_FIELD: "معيار"}


def test_idea_fields_from_metadata_absent_is_none():
    assert idea_fields_from_metadata({}) is None
    assert idea_fields_from_metadata(None) is None


def test_idea_fields_from_metadata_rejects_malformed():
    with pytest.raises(ValueError):
        idea_fields_from_metadata({IDEA_FIELDS_KEY: "نص"})
    with pytest.raises(ValueError):
        idea_fields_from_metadata({IDEA_FIELDS_KEY: {REASON_FIELD: "سبب"}})
