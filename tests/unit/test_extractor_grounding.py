"""GeminiExtractor grounding wiring (synthetic fixtures, no provider calls)."""

import logging
from types import SimpleNamespace

from app.adapters.extraction.gemini import GeminiExtractor
from app.domain.extraction import ExtractedIdea

PAGE = "الصبر مفتاح الفرج وهو من أعظم الأخلاق التي يحتاجها الإنسان في حياته كلها. قال الحكيم إن من صبر ظفر ومن جد وجد."
SRC = SimpleNamespace(storage_path="x", id="s1")


def _ex(monkeypatch, pages):
    ex = GeminiExtractor(client=object(), model="m")
    monkeypatch.setattr(GeminiExtractor, "_pdf_pages", staticmethod(lambda path: pages))
    return ex


def _i(n, q):
    return ExtractedIdea(n, "الصبر", "الصبر مفتاح الفرج", original_text=q)


GOOD = "الصبر مفتاح الفرج وهو من أعظم الأخلاق"
BAD = "جملة مخترعة لا وجود لها في الكتاب أبدا"


def test_minority_ungrounded_dropped_flagged_and_renumbered(monkeypatch, caplog):
    ex = _ex(monkeypatch, [PAGE] * 4)
    ideas = [_i(1, GOOD), _i(2, GOOD), _i(3, BAD), _i(4, GOOD)]
    with caplog.at_level(logging.INFO):
        out, rep = ex._apply_grounding(SRC, ideas)
    assert [i.position for i in out] == [1, 2, 3] and {i.grounding for i in out} == {"grounded_exact"}
    assert rep.mode == "dropped" and rep.dropped == 1 and "GROUNDING_REPORT" in caplog.text


def test_majority_failure_keeps_all_and_flags(monkeypatch, caplog):
    ex = _ex(monkeypatch, [PAGE] * 4)
    ideas = [_i(1, GOOD), _i(2, BAD), _i(3, BAD)]
    with caplog.at_level(logging.WARNING):
        out, rep = ex._apply_grounding(SRC, ideas)
    assert len(out) == 3 and rep.mode == "flagged_only"
    assert [i.grounding for i in out] == ["grounded_exact", "ungrounded", "ungrounded"]
    assert "GROUNDING_REPORT" in caplog.text


def test_low_text_density_is_unchecked_and_flagged(monkeypatch, caplog):
    ex = _ex(monkeypatch, [PAGE, "", "", ""])
    with caplog.at_level(logging.WARNING):
        out, rep = ex._apply_grounding(SRC, [_i(1, BAD)])
    assert rep.checked is False and rep.reason.startswith("low_text_density")
    assert out[0].grounding == "unchecked" and "GROUNDING_UNCHECKED" in caplog.text


def test_unreadable_pdf_is_flagged_not_silent(monkeypatch, caplog):
    ex = _ex(monkeypatch, None)
    with caplog.at_level(logging.WARNING):
        out, rep = ex._apply_grounding(SRC, [_i(1, GOOD)])
    assert rep.reason == "pdf_text_error" and out[0].grounding == "unchecked"
