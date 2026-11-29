"""Full-cycle unit tests for the phase-1 source-ingestion framework.

Covers the plan's acceptance behaviors for sync: first import, idempotent
re-import (no duplication), upstream update reflection, declared deletion
policy (flag-and-retain), bounded automatic retry with visible failure state,
and the RSS/text connectors.
"""
from datetime import datetime, timezone

import pytest

from app.domain.source_ingest import (
    ImportedItem, ItemDisposition, SourceRegistration, SyncStatus, classify_fetch,
)
from app.application.source_connectors.rss import parse_feed
from app.application.source_connectors.text import import_text

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

RSS_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>t</title>
<item><guid>post-1</guid><title>أول</title><description>نص أول</description><link>https://example.com/1</link></item>
<item><guid>post-2</guid><title>ثان</title><description>نص ثان</description><link>https://example.com/2</link></item>
</channel></rss>""".encode("utf-8")


def item(ext_id, text):
    import hashlib
    return ImportedItem(ext_id, ext_id, text, hashlib.sha256(text.encode()).hexdigest())


def test_registration_tracks_visible_status():
    reg = SourceRegistration.register("rss", "https://example.com/feed", "مثال")
    assert reg.last_sync_status is SyncStatus.NEVER_RUN and reg.active
    ok = reg.sync_succeeded(NOW, 5)
    assert ok.last_sync_status is SyncStatus.SUCCESS and ok.last_item_count == 5
    assert ok.last_error is None and ok.consecutive_failures == 0


def test_registration_requires_kind_and_locator():
    with pytest.raises(ValueError):
        SourceRegistration.register("", "https://x", "y")
    with pytest.raises(ValueError):
        SourceRegistration.register("rss", " ", "y")


def test_failure_schedules_bounded_retry_then_stops():
    reg = SourceRegistration.register("rss", "https://example.com/feed", "مثال")
    failed = reg.sync_failed(NOW, "timeout")
    assert failed.last_sync_status is SyncStatus.FAILED and failed.last_error == "timeout"
    assert failed.retry_due(max_retries=3)
    for _ in range(2):
        failed = failed.sync_failed(NOW, "timeout")
    assert failed.consecutive_failures == 3
    assert not failed.retry_due(max_retries=3)  # retry is bounded, state stays visible


def test_first_fetch_is_all_new_and_reimport_never_duplicates():
    fetched = [item("a", "1"), item("b", "2")]
    first = classify_fetch(fetched, {})
    assert len(first.by(ItemDisposition.NEW)) == 2
    stored = {c.item.external_id: c.item.content_sha256 for c in first.classified}
    second = classify_fetch(fetched, stored)
    assert len(second.by(ItemDisposition.UNCHANGED)) == 2
    assert not second.by(ItemDisposition.NEW) and not second.by(ItemDisposition.UPDATED)


def test_upstream_update_is_reflected():
    stored = {"a": item("a", "old").content_sha256}
    result = classify_fetch([item("a", "new")], stored)
    assert [c.disposition for c in result.classified] == [ItemDisposition.UPDATED]


def test_missing_upstream_item_is_flagged_and_retained():
    stored = {"a": item("a", "1").content_sha256, "b": item("b", "2").content_sha256}
    result = classify_fetch([item("a", "1")], stored)
    missing = result.by(ItemDisposition.MISSING)
    assert len(missing) == 1 and missing[0].item.external_id == "b"


def test_duplicate_external_id_in_one_fetch_is_rejected():
    with pytest.raises(ValueError):
        classify_fetch([item("a", "1"), item("a", "2")], {})


def test_rss_connector_parses_items_with_stable_ids():
    items = parse_feed(RSS_SAMPLE)
    assert [i.external_id for i in items] == ["post-1", "post-2"]
    assert items[0].metadata["link"] == "https://example.com/1"
    again = parse_feed(RSS_SAMPLE)
    assert [i.content_sha256 for i in again] == [i.content_sha256 for i in items]


def test_rss_connector_rejects_unparseable_feed():
    with pytest.raises(ValueError):
        parse_feed(b"not a feed at all <<<")


def test_text_connector_deduplicates_by_content():
    first = import_text("doc-1", "محتوى")
    assert len(first) == 1 and first[0].external_id == "doc-1"
    assert import_text("doc-1", "محتوى")[0].content_sha256 == first[0].content_sha256
    with pytest.raises(ValueError):
        import_text(" ", "x")
