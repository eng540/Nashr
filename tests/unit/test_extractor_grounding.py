"""GeminiExtractor grounding wiring (synthetic fixtures, no provider calls)."""

from types import SimpleNamespace

from app.adapters.extraction.gemini import GeminiExtractor
from app.domain.extraction import ExtractedIdea

TEXT = ("الصبر مفتاح الفرج وهو من أعظم الأخلاق التي يحتاجها الإنسان في حياته كلها. " * 5
        + "قال الحكيم إن من صبر ظفر ومن جد وجد في كل أمر من أموره.")


def _extractor(monkeypatch, text):
    ex = GeminiExtractor(client=object(), model="m")
    monkeypatch.setattr(GeminiExtractor, "_pdf_text", staticmethod(lambda path: text))
    return ex


def test_ungrounded_ideas_dropped_and_renumbered(monkeypatch):
    ex = _extractor(monkeypatch, TEXT)
    ideas = [
        ExtractedIdea(1, "a", "c", original_text="قال الحكيم إن من صبر ظفر ومن جد وجد"),
        ExtractedIdea(2, "b", "c", original_text="جملة مخترعة لا وجود لها في الكتاب أبدا"),
        ExtractedIdea(3, "c", "c", original_text="الصبر مفتاح الفرج وهو من أعظم الأخلاق"),
    ]
    out = ex._apply_grounding(SimpleNamespace(storage_path="x"), ideas)
    assert [i.position for i in out] == [1, 2] and [i.title for i in out] == ["a", "c"]
    assert ex.last_grounding_report == {"checked": True, "kept": 2, "rejected": 1}


def test_scanned_pdf_keeps_ideas_but_flags_unchecked(monkeypatch):
    ex = _extractor(monkeypatch, "")
    ideas = [ExtractedIdea(1, "a", "c", original_text="anything at all here")]
    assert ex._apply_grounding(SimpleNamespace(storage_path="x"), ideas) == ideas
    assert ex.last_grounding_report["checked"] is False
