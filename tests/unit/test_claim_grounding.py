"""Fixture tests for the claim grounding check (synthetic fixtures, not live data)."""

from app.domain.claim_grounding import check_card, normalize, split_cards

SOURCE = "قالت وزارة الخارجية الإسرائيلية إن هدف إسرائيل \"واضح ولم يتغير\" وهو نزع سلاح حركة حماس."


def test_grounded_card_passes_with_diacritics_and_alef_variants():
    card = {"claim": "هدف إسرائيل نزع سلاح حماس", "source_quote": "هدف اسرائيل واضح ولم يتغير", "entities": ["حماس"]}
    assert check_card(SOURCE, card).grounded


def test_invented_quote_rejected():
    card = {"claim": "x", "source_quote": "اتفق الطرفان على هدنة طويلة الأمد", "entities": []}
    assert "quote_not_in_source" in check_card(SOURCE, card).reasons


def test_invented_entity_rejected():
    card = {"claim": "x", "source_quote": "هدف إسرائيل واضح ولم يتغير", "entities": ["ترامب"]}
    assert any(r.startswith("entity_not_in_source") for r in check_card(SOURCE, card).reasons)


def test_missing_quote_rejected_and_split():
    good = {"claim": "c", "source_quote": "نزع سلاح حركة حماس", "entities": []}
    bad = {"claim": "c", "entities": []}
    accepted, rejected = split_cards(SOURCE, [good, bad])
    assert accepted == [good] and rejected[0][1].reasons == ("missing_or_short_quote",)


def test_normalize_idempotent():
    assert normalize(normalize(SOURCE)) == normalize(SOURCE)


def test_ground_ideas_uses_original_text():
    from app.domain.claim_grounding import ground_ideas
    from app.domain.extraction import ExtractedIdea

    ok = ExtractedIdea(1, "t", "c", original_text="هدف إسرائيل واضح ولم يتغير")
    no_span = ExtractedIdea(2, "t", "c", original_text=None)
    fake = ExtractedIdea(3, "t", "c", original_text="نص غير موجود في المصدر إطلاقا")
    accepted, rejected = ground_ideas(SOURCE, [ok, no_span, fake])
    assert accepted == [ok] and rejected == [no_span, fake]
