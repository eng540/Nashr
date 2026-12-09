import pytest

from app.domain.idea_engine import AUDIENCES, ENGINE_NAMES, generate_ideas
from app.domain.series_engine import BRANCH_NAMES, MAX_EPISODES_PER_BRANCH, build_series

TOPIC = "صب الأسقف الخرسانية"


def test_ideas_are_skeletons_never_persisted_and_need_sources():
    r = generate_ideas(TOPIC)
    assert r["persisted"] is False and r["ideas"]
    for i in r["ideas"]:
        assert i["needs_sources"] is True
        assert set(i["idea_fields"]) == {"reason", "decision_criterion", "mistake_avoided", "question_before_deciding"}
        assert all(v.strip() for v in i["idea_fields"].values())


def test_not_a_blind_cross_product():
    r = generate_ideas(TOPIC, limit=40)
    assert r["considered"] < len(ENGINE_NAMES) * len(AUDIENCES)
    pairs = {(i["engine"], i["audience"]) for i in r["ideas"]}
    assert ("scenarios", "buyer") not in pairs  # rule table excludes it


def test_limit_and_ranking_order():
    r = generate_ideas(TOPIC, limit=5)
    scores = [i["score"] for i in r["ideas"]]
    assert len(r["ideas"]) == 5 and scores == sorted(scores, reverse=True)


def test_gaps_engine_rises_when_bank_has_no_coverage():
    empty = generate_ideas(TOPIC, engines=["gaps", "risks"], limit=1)
    covered = [(str(n), f"{TOPIC} نص رقم {n} عن الموضوع") for n in range(60)]
    full = generate_ideas(TOPIC, corpus=covered, engines=["gaps", "risks"], limit=1)
    assert empty["ideas"][0]["engine"] == "gaps"
    assert full["coverage_in_bank"] > empty["coverage_in_bank"]


def test_duplicate_of_bank_is_dropped():
    first = generate_ideas(TOPIC, engines=["questions"], audiences=["owner"], limit=1)["ideas"][0]
    corpus = [("x1", first["title"] + "\n" + first["idea_fields"]["question_before_deciding"])]
    again = generate_ideas(TOPIC, corpus=corpus, engines=["questions"], audiences=["owner"], limit=1)
    assert again["dropped_duplicates"] == 1 and again["ideas"] == []


@pytest.mark.parametrize("kw", [dict(topic=" "), dict(topic="x" * 201), dict(topic=TOPIC, audiences=["nope"]), dict(topic=TOPIC, engines=["nope"])])
def test_invalid_input_rejected_in_arabic_or_named(kw):
    with pytest.raises(ValueError):
        generate_ideas(**kw)


def test_series_tree_shape_and_followups():
    s = build_series("شراء أرض للبناء")
    assert s["persisted"] is False and s["depth"] == 3
    assert [b["branch"] for b in s["branches"]] == list(BRANCH_NAMES)
    eps = [e for b in s["branches"] for e in b["episodes"]]
    assert eps and s["episode_count"] == len(eps)
    assert all(e["needs_sources"] and len(e["opens_questions"]) == 2 for e in eps)
    assert len({e["title"] for e in eps}) == len(eps)


def test_series_branch_selection_and_caps():
    s = build_series("شراء أرض للبناء", branches=["finding_mistakes"], episodes_per_branch=99)
    assert len(s["branches"]) == 1 and len(s["branches"][0]["episodes"]) <= MAX_EPISODES_PER_BRANCH


def test_series_drops_episode_duplicating_bank():
    base = build_series("شراء أرض للبناء", branches=["before_decision"], episodes_per_branch=1)
    t = base["branches"][0]["episodes"][0]["title"]
    s = build_series("شراء أرض للبناء", corpus=[("b1", t)], branches=["before_decision"], episodes_per_branch=1)
    assert s["dropped_duplicates"] == 1 and s["episode_count"] == 0


@pytest.mark.parametrize("kw", [dict(central_idea=""), dict(central_idea="س", branches=["x"]), dict(central_idea="س", audience="x")])
def test_series_invalid_input(kw):
    with pytest.raises(ValueError):
        build_series(**kw)


def test_top_results_span_engines_not_one_engine_variants():
    engines = {i["engine"] for i in generate_ideas(TOPIC, limit=7)["ideas"]}
    assert len(engines) == 7
