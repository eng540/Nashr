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


def test_zip_bomb_rejected():
    import io, zipfile
    import pytest
    from app.application.source_connectors import documents
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xhtml", "<p>" + "a" * 60_000_000 + "</p>")
    with pytest.raises(ValueError):
        documents.import_epub("b", buf.getvalue())


def test_resolve_public_rejects_private(monkeypatch):
    import pytest
    from app.application import source_fetch
    for u in ("http://127.0.0.1/x", "http://169.254.169.254/", "ftp://example.org/", "file:///etc/passwd", "http://[::1]/"):
        with pytest.raises(ValueError):
            source_fetch.resolve_public(u)


def _forge_sizes(raw: bytes, fake: int) -> bytes:
    """Rewrite uncompressed-size fields in local and central headers to a small lie."""
    import struct
    b = bytearray(raw)
    i = 0
    while True:
        i = b.find(b"PK\x03\x04", i)
        if i < 0:
            break
        struct.pack_into("<I", b, i + 22, fake)
        i += 4
    i = 0
    while True:
        i = b.find(b"PK\x01\x02", i)
        if i < 0:
            break
        struct.pack_into("<I", b, i + 24, fake)
        i += 4
    return bytes(b)


def test_forged_header_cannot_inflate_output():
    """Forged sizes: zipfile truncates at the declared size and fails CRC, so it cannot
    inflate output. This asserts rejection only; the cap itself is tested in test_source_hardening."""
    import io, zipfile
    import pytest
    from app.application.source_connectors import documents
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xhtml", "<p>" + "a" * 60_000_000 + "</p>")
    forged = _forge_sizes(buf.getvalue(), 100)
    with pytest.raises(ValueError):
        documents.import_epub("b", forged)


def test_benign_epub_and_many_entries():
    import io, zipfile
    import pytest
    from app.application.source_connectors import documents
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("c1.xhtml", "<html><title>فصل</title><body><p>نص عربي عادي هنا</p></body></html>")
    assert documents.import_epub("ok", buf.getvalue())
    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, "w") as z:
        for n in range(2100):
            z.writestr(f"f{n}.txt", "x")
    with pytest.raises(ValueError):
        documents.import_epub("many", buf2.getvalue())
