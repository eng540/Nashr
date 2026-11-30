"""Fixture tests for the claim grounding check (synthetic fixtures, not live data)."""

from app.domain.claim_grounding import (
    GROUNDED, UNGROUNDED, UNVERIFIABLE, apply_policy, check_card, grade_ideas, normalize,
)
from app.domain.extraction import ExtractedIdea

SOURCE = "قالت وزارة الخارجية الإسرائيلية إن هدف إسرائيل \"واضح ولم يتغير\" وهو نزع سلاح حركة حماس."


def test_grounded_card_passes_with_diacritics_and_alef_variants():
    card = {"claim": "هدف إسرائيل نزع سلاح حماس", "source_quote": "هدف اسرائيل واضح ولم يتغير", "entities": ["حماس"]}
    assert check_card(SOURCE, card).status == GROUNDED


def test_invented_quote_ungrounded():
    card = {"claim": "x", "source_quote": "اتفق الطرفان على هدنة طويلة الأمد", "entities": []}
    r = check_card(SOURCE, card)
    assert r.status == UNGROUNDED and "quote_not_in_source" in r.reasons


def test_invented_entity_ungrounded():
    card = {"claim": "هدف إسرائيل", "source_quote": "هدف إسرائيل واضح ولم يتغير", "entities": ["ترامب"]}
    assert any(x.startswith("entity_not_in_source") for x in check_card(SOURCE, card).reasons)


def test_short_or_missing_quote_is_unverifiable_not_rejected():
    assert check_card(SOURCE, {"claim": "c", "source_quote": None}).status == UNVERIFIABLE
    assert check_card(SOURCE, {"claim": "c", "source_quote": "حماس"}).status == UNVERIFIABLE


def test_bidi_and_zero_width_marks_ignored():
    q = "\u200fهدف\u200b إسرائيل واضح\u202c ولم يتغير"
    assert check_card(SOURCE, {"claim": "هدف إسرائيل", "source_quote": q}).status == GROUNDED


def test_reversed_pdf_text_still_matches():
    reversed_source = normalize(SOURCE)[::-1]
    card = {"claim": "هدف إسرائيل", "source_quote": "هدف إسرائيل واضح ولم يتغير"}
    assert check_card(reversed_source, card).status == GROUNDED


def test_claim_with_no_overlap_to_quote_ungrounded():
    card = {"claim": "الاقتصاد العالمي ينمو", "source_quote": "هدف إسرائيل واضح ولم يتغير"}
    assert "claim_shares_no_word_with_quote" in check_card(SOURCE, card).reasons


def test_normalize_idempotent():
    assert normalize(normalize(SOURCE)) == normalize(SOURCE)


def _idea(n, quote):
    return ExtractedIdea(n, "هدف إسرائيل", "هدف إسرائيل واضح", original_text=quote)


def test_policy_drops_minority_of_ungrounded():
    ideas = [_idea(i, "هدف إسرائيل واضح ولم يتغير") for i in (1, 2, 3)] + [_idea(4, "نص مخترع لا وجود له في المصدر")]
    keep, report = apply_policy(ideas, grade_ideas(SOURCE, ideas))
    assert keep == [0, 1, 2] and report.mode == "dropped" and report.dropped == 1


def test_policy_flags_instead_of_dropping_when_most_fail():
    ideas = [_idea(1, "هدف إسرائيل واضح ولم يتغير")] + [_idea(i, "نص مخترع لا وجود له في المصدر") for i in (2, 3, 4)]
    keep, report = apply_policy(ideas, grade_ideas(SOURCE, ideas))
    assert keep == [0, 1, 2, 3] and report.mode == "flagged_only" and report.dropped == 0


def test_policy_keeps_all_when_nothing_grounded():
    ideas = [_idea(1, "نص مخترع لا وجود له في المصدر")]
    keep, report = apply_policy(ideas, grade_ideas(SOURCE, ideas))
    assert keep == [0] and report.mode == "flagged_only"


def test_skeleton_tier_tolerates_broken_lam_alef_and_spaces():
    src = "ثم بين ان الصبر عموما ينقسم الي ثالثه اقسام هي اوال صبر علي الطاعه حتي يفعلها"
    card = {"claim": "الصبر ينقسم", "source_quote": "ثم بين أن الصبر عموماً ينقسم إلى ثلاثة أقسام هي أولا صبر على الطاعة حتى يفعلها"}
    r = check_card(src, card)
    assert r.status == GROUNDED and r.match in ("skeleton", "words")


def test_words_tier_tolerates_scrambled_order_but_not_invented_words():
    src = "الصبر مفتاح الفرج والشكر قرين النعمة والعلم نور القلوب والحلم زينة العقل"
    scrambled = {"claim": "الصبر مفتاح", "source_quote": "الفرج مفتاح الصبر والنعمة قرين الشكر والعلم نور القلوب"}
    assert check_card(src, scrambled).match == "words"
    invented = {"claim": "الصبر مفتاح", "source_quote": "الفرج مفتاح الحرب والسلاح قرين الجيش والعلم نور الطيران"}
    assert check_card(src, invented).status == UNGROUNDED
