"""Unit tests for the figure watch diff (phase 3 design, sections 1.4 and 2.2)."""
from app.domain.figure_watch import FIGURE_WATCH, FigureWatch, diff_items
from app.domain.source_suggestions import SourceItem, is_official_url

CCI = "https://www.stats.gov.sa/ar/w/cci"
ENTRY = FigureWatch(figure="التغير السنوي في الرقم القياسي لتكلفة البناء (٪)",
                    url=CCI, value="2.3", markers=("تكلفة", "البناء"))
PERMITS = FigureWatch(figure="تصاريح البناء (شهريًا)", url="https://www.stats.gov.sa/ar/w/permits",
                      value="5828", markers=("تصاريح",))


def item(url, content):
    return SourceItem(name="GASTAT", url=url, title="", content=content)


def test_value_present_no_flag():
    assert diff_items([item(CCI, "بلغ التغير السنوي في الرقم القياسي لتكلفة البناء 2.3٪")],
                      watch=(ENTRY,)) == []


def test_changed_value_flags_with_candidates():
    flags = diff_items([item(CCI, "ارتفع الرقم القياسي لتكلفة البناء بنسبة 3.1٪ سنويًا")],
                       watch=(ENTRY,))
    assert flags == [{"figure": ENTRY.figure, "old": "2.3", "new": ["3.1"], "source_url": CCI}]


def test_arabic_indic_digits_folded():
    assert diff_items([item(CCI, "التغير السنوي في تكلفة البناء ٢٫٣٪")], watch=(ENTRY,)) == []


def test_thousands_separators_ignored():
    assert diff_items([item(PERMITS.url, "بلغ عدد تصاريح البناء 5,828 تصريحًا")],
                      watch=(PERMITS,)) == []
    flags = diff_items([item(PERMITS.url, "بلغ عدد تصاريح البناء 5,621 تصريحًا")],
                       watch=(PERMITS,))
    assert flags[0]["old"] == "5828" and "5621" in flags[0]["new"]


def test_other_page_never_flags():
    assert diff_items([item("https://www.stats.gov.sa/ar/w/other",
                            "تكلفة البناء ارتفعت 9.9٪")], watch=(ENTRY,)) == []


def test_trailing_slash_tolerated():
    assert diff_items([item(CCI + "/", "تكلفة البناء 2.3")], watch=(ENTRY,)) == []


def test_markers_absent_no_flag():
    assert diff_items([item(CCI, "أسعار العقارات ارتفعت 4.5٪")], watch=(ENTRY,)) == []


def test_page_without_numbers_flags_nothing():
    # navigation-only read (registration list section B) must not produce noise
    assert diff_items([item(CCI, "تكلفة البناء - الرئيسية - الإحصاءات - تسجيل الدخول")],
                      watch=(ENTRY,)) == []


def test_value_seen_in_any_item_quiets_entry():
    items = [item(CCI, "تكلفة البناء 9.9"), item(CCI, "تكلفة البناء 2.3")]
    assert diff_items(items, watch=(ENTRY,)) == []


def test_candidates_bounded_and_distinct():
    text = "تكلفة البناء " + " ".join(f"{i}.{i}" for i in range(10))
    flags = diff_items([item(CCI, text)], watch=(ENTRY,))
    assert flags[0]["new"] == ["0.0", "1.1", "2.2", "3.3", "4.4"]


def test_shipped_table_is_official_and_well_formed():
    assert FIGURE_WATCH, "the watch table must not silently go empty"
    for entry in FIGURE_WATCH:
        assert is_official_url(entry.url), entry.url
        assert entry.value and entry.value.replace(".", "").isdigit()
        assert all(m.strip() for m in entry.markers)
