import io, zipfile
import pytest
import docx
from app.application.source_connectors.webpage import import_page
from app.application.source_connectors.documents import import_docx, import_epub

HTML = "<html><head><title>عنوان</title><script>x=1</script></head><body><p>فقرة</p></body></html>"


def test_web_page_text_title_and_url_reference():
    [i] = import_page("https://example.com/a", HTML)
    assert i.title == "عنوان" and i.content == "فقرة" and "x=1" not in i.content
    assert i.external_id == "https://example.com/a" and i.metadata["url"] == i.external_id
    assert import_page("https://example.com/a", HTML)[0].content_sha256 == i.content_sha256


def test_web_page_rejects_bad_url_and_empty():
    with pytest.raises(ValueError):
        import_page("ftp://x", HTML)
    with pytest.raises(ValueError):
        import_page("https://x", "<html><script>1</script></html>")


def test_docx_import_and_failure():
    d = docx.Document(); d.add_paragraph("نص وورد"); b = io.BytesIO(); d.save(b)
    [i] = import_docx("d1", b.getvalue())
    assert i.content == "نص وورد"
    with pytest.raises(ValueError):
        import_docx("d1", b"junk")


def test_epub_chapters_are_separate_items():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("c1.xhtml", "<html><body><p>one</p></body></html>")
        z.writestr("c2.xhtml", "<html><body><p>two</p></body></html>")
    items = import_epub("book", b.getvalue())
    assert [i.external_id for i in items] == ["book#c1.xhtml", "book#c2.xhtml"]
    with pytest.raises(ValueError):
        import_epub("book", b"junk")
