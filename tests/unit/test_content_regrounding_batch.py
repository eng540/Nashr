"""Unit tests for app/application/content_regrounding.py. DB-free, no I/O."""


from unittest.mock import patch

from app.application.content_regrounding import (
    REPORT_ONLY,
    SKIP_NO_CLAIMS,
    SKIP_NO_SOURCES,
    SKIP_PRESERVE,
    SKIP_UNCHANGED,
    WRITE,
    ArtifactView,
    execute_regrounding,
    merge_grounding,
    plan_regrounding,
)

SOURCE = "تنص اشتراطات البناء على أن لا يقل عرض الشارع عن ١٥ مترا في المناطق السكنية."
CLAIM = "لا يقل عرض الشارع عن ١٥ مترا في المناطق السكنية."


def art(i, content=CLAIM, status="DRAFT", metadata=None):
    return ArtifactView(id=f"a{i}", content=content, editorial_status=status,
                        metadata=metadata, updated_at=f"2026-12-0{i}T00:00:00Z")


def test_plan_writes_draft_with_claim():
    [a] = plan_regrounding([art(1)], {"sbc": SOURCE}, checked_at="t")
    assert a.action == WRITE and a.expected_updated_at == "2026-12-01T00:00:00Z"
    assert a.payload["verdict"] == "grounded"


def test_plan_report_only_for_non_draft():
    [a] = plan_regrounding([art(1, status="APPROVED")], {"sbc": SOURCE}, checked_at="t")
    assert a.action == REPORT_ONLY and a.payload is not None  # verdict kept for the report


def test_plan_skip_no_claims_without_prior_payload():
    [a] = plan_regrounding([art(1, content="نص أدبي بلا أرقام")], {"sbc": SOURCE}, checked_at="t")
    assert a.action == SKIP_NO_CLAIMS and a.payload is None


def test_plan_skip_unchanged_is_idempotent():
    [first] = plan_regrounding([art(1)], {"sbc": SOURCE}, checked_at="t1")
    stored = merge_grounding(None, first.payload)
    # a later run with a new checked_at sees the same verdict/claims: skip
    [a] = plan_regrounding([art(1, metadata=stored)], {"sbc": SOURCE}, checked_at="t2")
    assert a.action == SKIP_UNCHANGED


def test_plan_rewrites_when_claims_change():
    [first] = plan_regrounding([art(1)], {"sbc": SOURCE}, checked_at="t1")
    stored = merge_grounding(None, first.payload)
    changed = CLAIM + "\nيجب أن يكون عرض المدخل ٩ أمتار كاملة"
    [a] = plan_regrounding([art(1, content=changed, metadata=stored)], {"sbc": SOURCE}, checked_at="t2")
    assert a.action == WRITE and a.payload["verdict"] == "ungrounded"


def test_merge_grounding_preserves_other_keys():
    merged = merge_grounding({"source_type": "ORIGINAL", "grounding": {"old": True}}, {"new": True})
    assert merged == {"source_type": "ORIGINAL", "grounding": {"new": True}}


def test_execute_writes_and_counts():
    actions = plan_regrounding([art(1), art(2), art(3, status="APPROVED"), art(4, content="بلا أرقام")],
                               {"sbc": SOURCE}, checked_at="t")
    seen = []
    report = execute_regrounding(actions, lambda i, *, expected_updated_at, payload: seen.append(i) or True)
    assert seen == ["a1", "a2"]
    assert (report.written, report.skipped_no_claims, report.report_only) == (2, 1, 1)
    assert report.stopped_at is None and report.error == ""


def test_execute_fail_closed_on_writer_false():
    actions = plan_regrounding([art(1), art(2)], {"sbc": SOURCE}, checked_at="t")
    seen = []
    report = execute_regrounding(actions, lambda i, *, expected_updated_at, payload: seen.append(i) or False)
    assert seen == ["a1"]  # second artifact never attempted
    assert report.written == 0 and report.stopped_at == "a1"
    assert report.error == "writer_conflict_or_mismatch"


def test_execute_fail_closed_on_writer_exception():
    actions = plan_regrounding([art(1), art(2)], {"sbc": SOURCE}, checked_at="t")

    def boom(i, *, expected_updated_at, payload):
        raise RuntimeError("api 409")

    report = execute_regrounding(actions, boom)
    assert report.written == 0 and report.stopped_at == "a1" and "RuntimeError" in report.error


def test_report_actions_are_the_plan():
    actions = plan_regrounding([art(1)], {"sbc": SOURCE}, checked_at="t")
    report = execute_regrounding(actions, lambda i, *, expected_updated_at, payload: True)
    assert report.total == 1 and len(report.actions) == 1 and report.actions[0].action == WRITE


GROUNDED_STORED = {"grounding": {"checker_version": "content-regrounding-v1", "checked_at": "t0",
                                 "verdict": "grounded", "counts": {"grounded": 1},
                                 "claims": [{"claim": CLAIM, "verdict": "grounded", "match_tier": "exact",
                                             "source_registration_id": "sbc", "reason": ""}]}}


def test_gate_empty_registry_plans_zero_writes():
    actions = plan_regrounding([art(1), art(2), art(3, content="بلا أرقام أو بنود هنا")], {}, checked_at="t")
    assert all(a.action == SKIP_NO_SOURCES for a in actions)
    assert not any(a.action == WRITE for a in actions)


def test_gate_failed_registry_plans_zero_writes():
    failed = {"sbc": "   ", "laiha": ""}
    actions = plan_regrounding([art(1)], failed, checked_at="t")
    assert [a.action for a in actions] == [SKIP_NO_SOURCES]


def test_gate_empty_registry_commits_nothing_through_execute():
    actions = plan_regrounding([art(1), art(2)], {}, checked_at="t")

    def forbidden_writer(i, *, expected_updated_at, payload):
        raise AssertionError("writer must never be called")

    report = execute_regrounding(actions, forbidden_writer)
    assert report.written == 0 and report.skipped_no_sources == 2 and report.stopped_at is None


def test_gate_loss_of_sources_preserves_stored_verdict():
    stored_item = art(1, metadata=dict(GROUNDED_STORED))
    actions = plan_regrounding([stored_item], {}, checked_at="t")
    assert [a.action for a in actions] == [SKIP_NO_SOURCES]  # stored grounded verdict untouched


def test_gate_unchecked_never_overwrites_stored():
    # defensive: if a future checker emits unchecked despite usable sources, stored evidence wins
    unchecked_payload = {"checker_version": "v2", "checked_at": "t", "verdict": "unchecked",
                         "sources": [{"id": "sbc", "sha256": "aaa"}],
                         "counts": {}, "claims": [{"claim": CLAIM, "verdict": "unchecked"}]}
    with patch("app.application.content_regrounding.artifact_grounding_payload", return_value=unchecked_payload):
        [a] = plan_regrounding([art(1, metadata=dict(GROUNDED_STORED))], {"sbc": SOURCE}, checked_at="t")
    assert a.action == SKIP_PRESERVE


def test_boundary_real_recheck_may_downgrade_with_sources():
    # with usable sources present, a claim that no longer matches IS written as ungrounded
    stored_item = art(1, content="يجب أن يكون عرض المدخل ٩ أمتار كاملة", metadata=dict(GROUNDED_STORED))
    [a] = plan_regrounding([stored_item], {"sbc": SOURCE}, checked_at="t")
    assert a.action == WRITE and a.payload["verdict"] == "ungrounded"


STORED_TWO_SOURCES = {"grounding": {"checker_version": "content-regrounding-v1", "checked_at": "t0",
                                    "verdict": "grounded", "counts": {"grounded": 1},
                                    "sources": [{"id": "sbc", "sha256": "aaa"}, {"id": "laiha", "sha256": "bbb"}],
                                    "claims": [{"claim": CLAIM, "verdict": "grounded", "match_tier": "exact",
                                                "source_registration_id": "sbc", "reason": ""}]}}


def test_gate_partial_source_loss_preserves_stored():
    # stored verdict was checked against two sources; only sbc remains, and the
    # claim still matches sbc, so a naive run would rewrite "grounded" on less coverage
    item = art(1, metadata=dict(STORED_TWO_SOURCES))
    [a] = plan_regrounding([item], {"sbc": SOURCE}, checked_at="t")
    assert a.action == SKIP_PRESERVE
    report = execute_regrounding([a], lambda i, *, expected_updated_at, payload: (_ for _ in ()).throw(AssertionError("no write")))
    assert report.written == 0 and report.skipped_preserve == 1


def test_same_source_set_allows_recheck():
    stored = {"grounding": {**STORED_TWO_SOURCES["grounding"], "sources": [{"id": "sbc", "sha256": "aaa"}]}}
    item = art(1, content=CLAIM + "\nادعاء جديد ٤٢ غير موجود", metadata=stored)
    [a] = plan_regrounding([item], {"sbc": SOURCE}, checked_at="t")
    assert a.action == WRITE  # not a subset: coverage unchanged, real re-check proceeds


def test_grown_source_set_allows_write():
    item = art(1, metadata=dict(STORED_TWO_SOURCES))
    other = "تنص اللائحة على أن لا يقل ارتفاع الدور عن ثلاثة أمتار ونصف"
    [a] = plan_regrounding([item], {"sbc": SOURCE, "laiha": other}, checked_at="t")
    assert a.action != SKIP_PRESERVE  # superset: coverage grew, re-check is safe
