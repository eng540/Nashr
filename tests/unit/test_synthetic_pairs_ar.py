"""Labelled SYNTHETIC Arabic/English pairs (tests/fixtures/synthetic_pairs_ar.py) through the real build_units + find_candidates.
Engineer-written, tiny, not independent: this pins today's behaviour and makes the known misses and false alarms visible.
It is NOT an accuracy, precision or recall claim. If a heuristic changes, update ACTUAL with the new outcome on purpose."""
from app.domain.unit_candidates import StoredItem, build_units, find_candidates
from tests.fixtures.synthetic_pairs_ar import P

# id -> kinds the pipeline emits for the pair (observed). Comment = how it compares with the human label.
ACTUAL = {
    "dup1": ["duplicates"],            # ok
    "dup2": ["duplicates"],            # ok
    "con1": ["polarity_conflict"],     # ok as a review flag (negation differs, near-identical text)
    "con2": ["contradicts"],           # ok
    "con3": ["polarity_conflict"],     # ok as a review flag
    "con_num": ["possibly_related"],   # MISS as a contradiction: a changed number is not detected
    "con_ant": ["possibly_related"],   # MISS as a contradiction: an antonym without negation is not detected
    "con_en": ["polarity_conflict"],   # ok as a review flag
    "ext1": ["extends"],               # ok
    "rel1": ["possibly_related"],      # ok
    "unr1": [],                        # ok
    "neg_adj": ["contradicts"],        # lucky: 'غير مباشر' vs 'مباشرا' is a real opposition, flagged by the cue-word rule
    "neg_adj_same": ["duplicates"],    # label extension; similarity >= 0.9 wins first (one added word): coarse
    "neg_word": ["duplicates"],        # label related; one dropped adverb gives >= 0.9: coarse
    "neg_no_in_name": ["extends"],     # ok
    "neg_question": ["contradicts"],   # FALSE ALARM: a question vs a negated statement is flagged as a contradiction
}


def _kinds(a, b):
    u, pr = build_units([StoredItem("a", "r1", a, "x"), StoredItem("b", "r2", b, "y")])
    r = find_candidates(u, pr)
    assert all(c["review_only"] for c in r["candidates"])
    return [c["kind"] for c in r["candidates"]]


def test_labelled_synthetic_pairs_behaviour_is_pinned():
    assert {p[0] for p in P} == set(ACTUAL)
    got = {pid: _kinds(a, b) for pid, a, b, _ in P}
    assert got == ACTUAL


def test_known_misses_and_false_alarms_are_exactly_these():
    """Fails if a miss disappears (good news that needs a deliberate update) or a new one appears."""
    want = {"contradiction": {"contradicts", "polarity_conflict"}}
    misses = sorted(pid for pid, a, b, t in P if t == "contradiction" and not (set(ACTUAL[pid]) & want["contradiction"]))
    false_alarms = sorted(pid for pid, a, b, t in P if t in ("related", "unrelated", "extension", "duplicate") and set(ACTUAL[pid]) & {"contradicts", "polarity_conflict"})
    assert misses == ["con_ant", "con_num"]
    assert false_alarms == ["neg_question"]
