import pytest
from app.domain.knowledge_model import UnitTypeRegistry, Relation, find_duplicates, similarity, BASE_TYPES


def test_seven_base_types_and_open_extension():
    r = UnitTypeRegistry()
    assert len(BASE_TYPES) == 7 and all(r.is_valid(t) for t in BASE_TYPES)
    assert not r.is_valid("hypothesis")
    for t in ("problem", "solution", "case", "experiment", "term", "hypothesis", "idea", "opinion", "knowledge_gap"):
        r.register(t)
    assert r.is_valid("knowledge_gap") and r.is_valid("fact")
    with pytest.raises(ValueError):
        r.register("Bad Name!")


def test_relations_validated():
    assert Relation("a", "b", "contradicts").kind == "contradicts"
    with pytest.raises(ValueError):
        Relation("a", "b", "loves")
    with pytest.raises(ValueError):
        Relation("a", "a", "supports")


def test_duplicate_detection_arabic_normalized():
    units = {"u1": "الخرسانة المسلحة مادة إنشائية", "u2": "الخرسانه المسلحه ماده انشائيه!",
             "u3": "موضوع مختلف تماما عن البناء"}
    d = find_duplicates(units)
    assert [(a, b) for a, b, _ in d] == [("u1", "u2")]
    assert similarity("a b", "") == 0.0
