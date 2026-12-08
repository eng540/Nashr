"""Unit tests for app/domain/content_regrounding.py. No I/O, no AI, no network."""

from app.domain.claim_grounding import normalize
from app.domain.content_regrounding import (
    CHECKER_VERSION,
    GROUNDED,
    GROUNDED_WEAK,
    NO_CLAIMS,
    UNCHECKED,
    UNGROUNDED,
    UNVERIFIABLE,
    artifact_grounding_payload,
    build_index,
    extract_claim_candidates,
    reground_claim,
)

SOURCE = (
    "تنص اشتراطات البناء على أن لا يقل عرض الشارع عن ١٥ مترا في المناطق السكنية. "
    "ويكون الحد الأدنى لارتفاع السور الخارجي مترا واحدا. "
    "مساحة القبو لا تتجاوز نصف مساحة الأرض."
)


def test_candidates_keep_digit_segments_and_drop_prose():
    content = "مقدمة عامة عن البناء بلا أرقام.\nلا يقل عرض الشارع عن ١٥ مترا.\nخاتمة شعرية جميلة"
    candidates = extract_claim_candidates(content)
    assert candidates == ["لا يقل عرض الشارع عن ١٥ مترا."] or candidates == ["لا يقل عرض الشارع عن ١٥ مترا"]


def test_candidates_keep_clause_markers_without_digits():
    content = "حسب المادة الخامسة من النظام يجب الالتزام الكامل بالاشتراطات"
    assert extract_claim_candidates(content) == [content]


def test_candidates_arabic_indic_digits_detected():
    assert extract_claim_candidates("الارتفاع ٣ أمتار فقط لا غير") == ["الارتفاع ٣ أمتار فقط لا غير"]


def test_candidates_dedup_and_order():
    content = "العرض 15 مترا.\nالعرض 15 مترا.\nالارتفاع 3 أمتار."
    candidates = extract_claim_candidates(content)
    assert len(candidates) == 2
    assert "العرض" in candidates[0]


def test_candidates_cap_and_empty():
    assert extract_claim_candidates("") == []
    many = "\n".join(f"بند رقم {i} من الكود السعودي للبناء" for i in range(80))
    assert len(extract_claim_candidates(many)) == 50


def test_exact_match_across_digit_normalisation():
    claim = "لا يقل عرض الشارع عن 15 مترا في المناطق السكنية"
    v = reground_claim(claim, {"sbc": build_index(SOURCE)})
    assert v.verdict == GROUNDED and v.match_tier == "exact" and v.source_id == "sbc"


def test_exact_match_reversed_visual_order():
    claim = "الحد الأدنى لارتفاع السور الخارجي مترا واحدا"
    source = "نص عادي. " + normalize(claim)[::-1] + " نص آخر."
    v = reground_claim(claim, {"sbc": build_index(source)})
    assert v.verdict == GROUNDED and v.match_tier == "exact"


def test_skeleton_tier_when_alefs_dropped():
    claim = "الحد الأدنى لارتفاع السور الخارجي مترا واحدا"
    broken = claim.replace("ا", "")
    assert len(broken.replace(" ", "")) >= 20
    v = reground_claim(broken, {"sbc": build_index(SOURCE)})
    assert v.verdict == GROUNDED_WEAK and v.match_tier == "skeleton"


def test_words_tier_when_order_scrambled():
    claim = "مترا واحدا خارجي السور لارتفاع الأدنى الحد"
    v = reground_claim(claim, {"sbc": build_index(SOURCE)})
    assert v.verdict == GROUNDED_WEAK and v.match_tier == "words"


def test_ungrounded_when_absent_everywhere():
    v = reground_claim("يجب أن يكون عرض المدخل ٩ أمتار كاملة", {"sbc": build_index(SOURCE)})
    assert v.verdict == UNGROUNDED and v.reason == "claim_not_in_any_named_source"


def test_unverifiable_when_too_short():
    v = reground_claim("٥٠", {"sbc": build_index(SOURCE)})
    assert v.verdict == UNVERIFIABLE and v.reason == "candidate_too_short"


def test_multi_source_records_matching_source():
    other = "تنص اللائحة على أن لا يقل ارتفاع الدور عن ثلاثة أمتار ونصف"
    v = reground_claim(
        "لا يقل ارتفاع الدور عن ثلاثة أمتار ونصف",
        {"sbc": build_index(SOURCE), "laiha": build_index(other)},
    )
    assert v.verdict == GROUNDED and v.source_id == "laiha"


def test_strongest_tier_wins_across_sources():
    claim = "الحد الأدنى لارتفاع السور الخارجي مترا واحدا"
    scrambled = "مترا واحدا خارجي السور لارتفاع الأدنى الحد في كل مكان"
    v = reground_claim(
        claim,
        {"scrambled": build_index(scrambled), "clean": build_index(SOURCE)},
    )
    assert v.verdict == GROUNDED and v.match_tier == "exact" and v.source_id == "clean"


def test_payload_unchecked_without_usable_source():
    p = artifact_grounding_payload("العرض 15 مترا.", {"sbc": "   "}, checked_at="2026-12-06T00:00:00Z")
    assert p["verdict"] == UNCHECKED
    assert p["claims"][0]["verdict"] == UNCHECKED
    assert p["claims"][0]["reason"] == "no_usable_source_text"


def test_payload_no_claims():
    p = artifact_grounding_payload("نص أدبي جميل بلا أرقام أو بنود", {"sbc": SOURCE}, checked_at="t")
    assert p["verdict"] == NO_CLAIMS and p["claims"] == [] and p["counts"] == {}


def test_payload_overall_precedence_and_counts():
    content = "لا يقل عرض الشارع عن ١٥ مترا في المناطق السكنية.\nيجب أن يكون عرض المدخل ٩ أمتار كاملة"
    p = artifact_grounding_payload(content, {"sbc": SOURCE}, checked_at="2026-12-06T00:00:00Z")
    assert p["verdict"] == UNGROUNDED
    assert p["counts"] == {GROUNDED: 1, UNGROUNDED: 1}
    assert p["checker_version"] == CHECKER_VERSION
    assert p["checked_at"] == "2026-12-06T00:00:00Z"


def test_payload_all_grounded():
    content = "لا يقل عرض الشارع عن ١٥ مترا في المناطق السكنية."
    p = artifact_grounding_payload(content, {"sbc": SOURCE}, checked_at="t")
    assert p["verdict"] == GROUNDED
    assert p["claims"][0]["source_registration_id"] == "sbc"


def test_payload_records_source_ids_and_hashes():
    p = artifact_grounding_payload("العرض 15 مترا مطابق للكود.", {"sbc": SOURCE, "empty": "  "}, checked_at="t")
    assert [r["id"] for r in p["sources"]] == ["sbc"]
    assert len(p["sources"][0]["sha256"]) == 16
    p2 = artifact_grounding_payload("العرض 15 مترا مطابق للكود.", {}, checked_at="t")
    assert p2["sources"] == []


def test_persian_digits_are_claim_candidates():
    assert extract_claim_candidates("الارتفاع ۱۵ مترا حسب الكود") == ["الارتفاع ۱۵ مترا حسب الكود"]


def test_persian_digits_exact_match_latin_source():
    v = reground_claim("لا يقل عرض الشارع عن ۱۵ مترا في المناطق السكنية", {"sbc": build_index(SOURCE)})
    assert v.verdict == GROUNDED and v.match_tier == "exact"
