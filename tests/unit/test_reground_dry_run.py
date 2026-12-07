"""Unit tests for scripts/reground_dry_run.py helpers. No network."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reground_dry_run.py"
spec = importlib.util.spec_from_file_location("reground_dry_run", SCRIPT)
dry_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dry_run)

ITEM = {
    "id": "b5f965e6-0000-4000-8000-000000000001",
    "kind": "TEXT",
    "status": "AVAILABLE",
    "content": "لا يقل عرض الشارع عن ١٥ مترا في المناطق السكنية.",
    "metadata": {"title": "عرض الشارع"},
    "review_status": "DRAFT",
    "review_note": None,
    "created_at": "2026-12-01T10:00:00",
    "updated_at": "2026-12-02T10:00:00",
}


def test_to_view_maps_payload_keys():
    v = dry_run.to_view(ITEM)
    assert v.id == ITEM["id"]
    assert v.editorial_status == "DRAFT"
    assert v.metadata == {"title": "عرض الشارع"}
    assert v.updated_at == "2026-12-02T10:00:00"


def test_to_view_tolerates_missing_metadata_and_dates():
    v = dry_run.to_view({"id": "x", "content": None, "review_status": "DRAFT"})
    assert v.metadata == {} and v.updated_at == "" and v.content is None


def test_summarize_counts_actions_and_verdicts():
    views = [dry_run.to_view(ITEM), dry_run.to_view({**ITEM, "id": "a2", "content": "نص أدبي بلا أرقام أو بنود"})]
    actions = dry_run.plan_regrounding(views, {}, checked_at="t")
    report = dry_run.summarize(actions, samples=5)
    assert report["items"] == 2
    # no sources: the write gate denies everything; verdicts stay visible for the report
    assert report["by_action"] == {"skip_no_sources": 2}
    assert report["by_verdict"] == {"unchecked": 2}  # both payloads say unchecked when the registry is empty
    assert report["samples"][0]["artifact_id"] == ITEM["id"]
    assert report["samples"][0]["verdict"] == "unchecked"


def test_summarize_respects_sample_cap():
    views = [dry_run.to_view({**ITEM, "id": f"a{i}"}) for i in range(10)]
    actions = dry_run.plan_regrounding(views, {}, checked_at="t")
    report = dry_run.summarize(actions, samples=3)
    assert len(report["samples"]) == 3


def test_load_items_file_list_and_wrapped(tmp_path):
    bare = tmp_path / "bare.json"
    bare.write_text('[{"id": "a", "content": "x", "review_status": "DRAFT"}]', encoding="utf-8")
    assert len(dry_run.load_items_file(str(bare))) == 1
    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text('{"items": [{"id": "b"}, {"id": "c"}]}', encoding="utf-8")
    assert [i["id"] for i in dry_run.load_items_file(str(wrapped))] == ["b", "c"]
