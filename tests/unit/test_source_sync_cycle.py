"""Whole-cycle proof on representative fixtures: import -> reimport -> update ->
missing upstream -> transient failure/retry -> status, plus pair classification."""
import hashlib
from datetime import datetime, timezone
from app.application.source_connectors.rss import parse_feed
from app.application.source_sync import MemoryStore, run_sync
from app.domain.source_ingest import SourceRegistration, SyncStatus
from app.domain.knowledge_model import classify_pair

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)


def feed(*entries):
    body = "".join(f"<item><guid>{g}</guid><title>{g}</title><description>{t}</description></item>" for g, t in entries)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


def test_full_sync_cycle():
    reg = SourceRegistration.register("rss", "https://e.com/f", "مصدر")
    store = MemoryStore()
    f1 = feed(("a", "نص أول"), ("b", "نص ثان"))
    reg, c = run_sync(reg, lambda: parse_feed(f1), store, NOW)
    assert c["NEW"] == 2 and reg.last_sync_status is SyncStatus.SUCCESS and len(store.items) == 2
    reg, c = run_sync(reg, lambda: parse_feed(f1), store, NOW)           # idempotent
    assert c["UNCHANGED"] == 2 and c["NEW"] == 0 and len(store.items) == 2
    f2 = feed(("a", "نص أول معدل"))                                       # a updated, b gone
    reg, c = run_sync(reg, lambda: parse_feed(f2), store, NOW)
    assert c["UPDATED"] == 1 and c["MISSING"] == 1
    assert "معدل" in store.items[(reg.id, "a")].content
    assert (reg.id, "b") in store.missing and (reg.id, "b") in store.items  # retained, flagged
    def boom(): raise TimeoutError("net down")
    before = dict(store.items)
    reg, c = run_sync(reg, boom, store, NOW)                              # transient failure
    assert reg.last_sync_status is SyncStatus.FAILED and reg.retry_due() and store.items == before
    reg, c = run_sync(reg, lambda: parse_feed(f2), store, NOW)            # retry recovers
    assert reg.last_sync_status is SyncStatus.SUCCESS and reg.consecutive_failures == 0


def test_pair_classification():
    assert classify_pair("الخرسانة تتحمل الضغط العالي", "الخرسانة لا تتحمل الضغط العالي") == "contradicts"
    assert classify_pair("الخرسانة تتحمل الضغط", "الخرسانة تتحمل الضغط العالي جدا") == "extends"
    assert classify_pair("الخرسانة تتحمل الضغط", "الخرسانة تتحمل الضغط") == "duplicates"
    assert classify_pair("موضوع أول", "شيء آخر تماما") is None
