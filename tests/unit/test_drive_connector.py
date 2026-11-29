"""Drive connector, offline. FIXTURE client only: no OAuth, token or network."""
import io
import pytest
from app.application.source_connectors import drive as d
from app.domain.source_errors import SourceError


def _docx(text):
    import docx
    b = io.BytesIO(); doc = docx.Document(); doc.add_paragraph(text); doc.save(b); return b.getvalue()


class Fake:
    def __init__(self, files, blobs, fail_list=False, fail_read=None):
        self.files, self.blobs, self.fail_list, self.fail_read, self.reads = files, blobs, fail_list, fail_read, []
    def list_folder(self, fid):
        if self.fail_list: raise RuntimeError("token ya29.SECRET")
        return self.files
    def read_file(self, fid, mime):
        self.reads.append(fid)
        if fid == self.fail_read: raise TimeoutError("ya29.SECRET")
        return self.blobs[fid]


F = lambda i, m, **k: {"id": i, "name": f"n{i}", "mimeType": m, **k}


def test_maps_types_and_reports_skips():
    files = [F("g1", d.GDOC, modifiedTime="2026-01-01T00:00:00Z"), F("t1", "text/plain", md5Checksum="abc"), F("w1", d.DOCX),
             F("f1", d.FOLDER), F("s1", d.SHORTCUT), F("x1", "image/png"), F("tr", "text/plain", trashed=True)]
    c = Fake(files, {"g1": "مستند جوجل".encode(), "t1": "نص عادي".encode(), "w1": _docx("نص وورد")})
    r = d.import_drive_folder(c, "root")
    assert [i.external_id for i in r.items] == ["g1", "t1", "w1"]
    assert [i.content for i in r.items] == ["مستند جوجل", "نص عادي", "نص وورد"]
    assert {s["id"]: s["reason"] for s in r.skipped} == {"f1": "folder", "s1": "shortcut", "x1": "unsupported_mime", "tr": "trashed"}
    assert c.reads == ["g1", "t1", "w1"]            # skipped files are never downloaded
    assert r.items[0].metadata["modified_time"] == "2026-01-01T00:00:00Z" and r.items[1].metadata["md5"] == "abc"
    assert all(len(i.content_sha256) == 64 for i in r.items)


def test_rename_keeps_identity_and_same_content_same_hash():
    a = d.import_drive_folder(Fake([F("g1", d.GDOC, name="old")], {"g1": b"same"}), "r").items[0]
    b = d.import_drive_folder(Fake([F("g1", d.GDOC, name="new")], {"g1": b"same"}), "r").items[0]
    assert a.external_id == b.external_id and a.content_sha256 == b.content_sha256 and a.title != b.title


@pytest.mark.parametrize("kw,code", [({"fail_list": True}, "FETCH_FAILED"), ({"fail_read": "t1"}, "FETCH_FAILED")])
def test_client_failure_fails_whole_sync_secret_safe(kw, code):
    c = Fake([F("g1", d.GDOC), F("t1", "text/plain")], {"g1": b"x", "t1": b"y"}, **kw)
    with pytest.raises(SourceError) as e:
        d.import_drive_folder(c, "r")
    assert e.value.code == code and "SECRET" not in repr(e.value) and e.value.__suppress_context__ is True and e.value.__cause__ is None


def test_bounds_and_integrity():
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F(str(i), "text/plain") for i in range(3)], {}), "r", max_files=2)
    assert e.value.code == "TOO_LARGE"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", "text/plain", size="10485761")], {}), "r")
    assert e.value.code == "TOO_LARGE"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", "text/plain")], {"a": b"x" * (d.MAX_FILE_BYTES + 1)}), "r")
    assert e.value.code == "TOO_LARGE"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", "text/plain"), F("a", "text/plain")], {"a": b"x"}), "r")
    assert e.value.code == "DUPLICATE_ID"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([{"name": "noid", "mimeType": "text/plain"}], {}), "r")
    assert e.value.code == "INVALID_ITEM"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", "text/plain")], {"a": b"   "}), "r")
    assert e.value.code == "CONTENT_EMPTY"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", "text/plain")], {"a": "a"}), "r")
    assert e.value.code == "CONTENT_UNREADABLE"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", "text/plain")], {"a": b"\xff\xfe\xfa"}), "r")
    assert e.value.code == "ENCODING_UNSUPPORTED"
    with pytest.raises(SourceError) as e: d.import_drive_folder(Fake([F("a", d.DOCX)], {"a": b"notzip"}), "r")
    assert e.value.code in ("CONTENT_UNREADABLE", "ARCHIVE_REJECTED")
    with pytest.raises(ValueError): d.import_drive_folder(Fake([], {}), " ")


def test_not_wired_into_scheduler_or_url_kinds():
    from app.application import source_scheduler as s
    assert "drive" not in s.URL_KINDS


def test_truncated_bom_bytes_are_typed_error_not_raw_decode_error():
    from app.application.source_connectors.encoding import decode_bytes
    for blob in (b"\xff\xfe\xfa", b"\xef\xbb\xbf\xff\xfe"):
        with pytest.raises(SourceError) as e: decode_bytes(blob)
        assert e.value.code == "ENCODING_UNSUPPORTED"


def test_listing_consumption_is_bounded_even_for_endless_iterator():
    pulled = {"n": 0}
    def endless():
        while True:
            pulled["n"] += 1
            if pulled["n"] > 7:       # guard: a consumer that does not stop at max_files + 1 fails cleanly, never hangs
                raise AssertionError("over-pulled")
            yield F(str(pulled["n"]), "text/plain")
    class C(Fake):
        def list_folder(self, fid): return endless()
    with pytest.raises(SourceError) as e: d.import_drive_folder(C([], {}), "r", max_files=5)
    assert e.value.code == "TOO_LARGE" and pulled["n"] == 6          # exactly max_files + 1 pulled, no more


def test_exactly_max_files_passes_and_listing_may_be_any_iterable():
    class C(Fake):
        def list_folder(self, fid): return (F(str(i), "text/plain") for i in range(3))
    r = d.import_drive_folder(C([], {"0": b"a", "1": b"b", "2": b"c"}), "r", max_files=3)
    assert len(r.items) == 3


def test_metadata_is_bounded_and_flat():
    f = F("g1", d.GDOC, modifiedTime="x" * 5_000_000, md5Checksum={"nested": ["a"]})
    m = d.import_drive_folder(Fake([f], {"g1": b"t"}), "r").items[0].metadata
    assert m["modified_time"] is None and m["md5"] is None and m["drive_file_id"] == "g1"
    ok = d.import_drive_folder(Fake([F("g2", d.GDOC, modifiedTime="2026-01-01T00:00:00Z")], {"g2": b"t"}), "r").items[0].metadata
    assert ok["modified_time"] == "2026-01-01T00:00:00Z"
