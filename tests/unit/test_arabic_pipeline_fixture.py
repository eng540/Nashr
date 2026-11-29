"""Synthetic pure-logic pipeline fixture (free, local). NOT end-to-end, NOT a browser or real-DB journey.
Connectors -> in-memory sync (MemoryStore) -> discovery over Unit objects that THIS TEST builds itself
(a test-local sentence stand-in): no production builder from stored items to knowledge units exists yet,
so that gap is open. Texts are hand-written synthetic challenge cases, not real corpus findings."""
import io
import re
import uuid
import zipfile
from datetime import datetime, timezone

import docx

from app.application.source_connectors import documents, rss, text
from app.application.source_sync import MemoryStore, run_sync
from app.domain.discovery import Unit, discover
from app.domain.knowledge_model import classify_pair, find_duplicates
from app.domain.source_ingest import SourceRegistration

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)
FACT = "الخرسانة المسلحة تحتاج معالجة بالماء سبعة ايام"
FACT_NEG = "الخرسانة المسلحة لا تحتاج معالجة بالماء سبعة ايام"
Q1 = "كيف احسب كمية حديد التسليح للسقف؟"
Q2 = "كيف احسب كمية حديد التسليح في السقف؟"


def _feed(items):
    body = "".join(f"<item><title>{t}</title><guid>{g}</guid><description>{d}</description></item>" for g, t, d in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>مدونة</title>{body}</channel></rss>'.encode()


def _docx(paragraphs):
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO(); d.save(buf); return buf.getvalue()


def _epub(chapters):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, title, body in chapters:
            z.writestr(name, f"<html><head><title>{title}</title></head><body><p>{body}</p></body></html>")
    return buf.getvalue()


def _reg(kind, locator):
    return SourceRegistration.register(kind, locator, locator)


def _units(store, reg_ids):
    out = []
    for (rid, ext), item in store.items.items():
        for n, sentence in enumerate(s.strip() for s in re.split(r"[\n.]", item.content) if s.strip()):
            kind = "question" if sentence.endswith("؟") else "fact"
            out.append(Unit(f"{ext}::{n}", kind, sentence.rstrip("؟"), reg_ids[rid]))
    return out


def test_pipeline_over_four_arabic_connectors():
    store = MemoryStore()
    regs = {
        "rss": _reg("rss", "https://example.org/feed"),
        "docx": _reg("docx", "manual-docx"),
        "epub": _reg("epub", "book-1"),
        "text": _reg("text", "note-1"),
    }
    fetchers = {
        "rss": lambda: rss.parse_feed(_feed([("a1", "المعالجة", FACT), ("a2", "السقف", Q1)])),
        "docx": lambda: documents.import_docx("manual-docx", _docx([FACT, Q2]), "دليل"),
        "epub": lambda: documents.import_epub("book-1", _epub([("c1.xhtml", "فصل", "الاسمنت البورتلاندي ينتج من الحجر الجيري")]), "كتاب"),
        "text": lambda: text.import_text("note-1", FACT_NEG + "\nما هو عمر الخرسانة الافتراضي؟", "ملاحظة"),
    }
    results = {}
    for k, reg in regs.items():
        new_reg, counts = run_sync(reg, fetchers[k], store, NOW)
        regs[k] = new_reg
        results[k] = counts
        assert new_reg.last_sync_status.value == "SUCCESS" and counts["NEW"] >= 1

    # idempotent re-sync: nothing new, nothing duplicated
    before = dict(store.items)
    for k, reg in regs.items():
        _, counts = run_sync(reg, fetchers[k], store, NOW)
        assert counts["NEW"] == 0 and counts["UPDATED"] == 0
    assert store.items == before

    # Arabic content survived intact (no mojibake / replacement characters)
    allcontent = " ".join(i.content for i in store.items.values())
    assert FACT in allcontent and "\ufffd" not in allcontent

    ids = {reg.id: k for k, reg in regs.items()}
    units = _units(store, ids)
    # duplicates: same fact in rss and docx
    dup = find_duplicates({u.id: u.text for u in units if u.kind == "fact"}, 0.9)
    assert any({a.split("::")[0], b.split("::")[0]} == {"a1", "manual-docx"} for a, b, _ in dup)
    # contradiction: the negated claim in the text note
    assert classify_pair(FACT, FACT_NEG) == "contradicts"
    assert classify_pair(FACT, FACT.replace("ايام", "أيام")) == "duplicates"  # hamza variant normalizes
    # Documented limitation, not a success: one inserted word drops Jaccard to 0.875, below the
    # 0.9 duplicate threshold, so a reworded near-duplicate is reported as "extends".
    assert classify_pair(FACT, "الخرسانة المسلحة تحتاج الى معالجة بالماء سبعة ايام") == "extends"
    assert classify_pair(FACT, "الاسمنت البورتلاندي ينتج من الحجر الجيري") is None

    findings = discover(units)
    categories = {f.category for f in findings}
    assert {"recurring_question", "single_source_claim"} <= categories  # Q1~Q2 across sources; cement fact single-source
    assert findings and all(f.evidence for f in findings)
    all_unit_ids = {u.id for u in units}
    assert all(set(f.evidence) <= all_unit_ids for f in findings)  # every finding traces to real units
    # unit ids trace back to stored source items
    assert all(u.id.split("::")[0] in {k[1] for k in store.items} for u in units)

    # upstream change: updated content is UPDATED, removed feed item is flagged not deleted
    _, c = run_sync(regs["rss"], lambda: rss.parse_feed(_feed([("a1", "المعالجة", FACT + " ويفضل الرش المتكرر")])), store, NOW)
    assert c["UPDATED"] == 1 and c["MISSING"] == 1
    assert (regs["rss"].id, "a2") in store.items and (regs["rss"].id, "a2") in store.missing
