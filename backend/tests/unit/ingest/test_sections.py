from filing_analyst.ingest.html import normalize_html
from filing_analyst.ingest.sections import Section, detect_sections
from tests.unit.ingest.test_html import doc


def secs(prefix: str, form: str) -> list[Section]:
    return detect_sections(doc(prefix), form)


def length(sections: list[Section], key: str) -> int:
    (s,) = [s for s in sections if s.key == key]
    return s.char_end - s.char_start


def test_aapl_10k_sections() -> None:
    s = secs("aapl_10k", "10-K")
    keys = [x.key for x in s]
    assert keys[0] == "cover" and {"1", "1A", "1C", "5", "7", "7A", "8", "9A", "15"} <= set(keys)
    assert length(s, "1A") > 40_000 and length(s, "7") > 10_000
    assert next(x for x in s if x.key == "1A").title.lower().startswith("risk factors")


def test_wmt_10k_sections() -> None:
    keys = {x.key for x in secs("wmt_10k", "10-K")}
    assert {"1", "1A", "7", "8"} <= keys


def test_10q_part_keys_aapl() -> None:
    keys = [x.key for x in secs("aapl_10q", "10-Q")]
    assert {"I-1", "I-2", "II-1A"} <= set(keys)


def test_10q_bank_layout_uses_title_fallback() -> None:
    s = secs("jpm_10q", "10-Q")
    keys = {x.key for x in s}
    assert {"I-1", "I-2", "II-1A"} <= keys
    assert length(s, "I-2") > 50_000


def test_sections_cover_text_without_overlap() -> None:
    for prefix, form in (("aapl_10k", "10-K"), ("aapl_10q", "10-Q"), ("jpm_10q", "10-Q")):
        s = secs(prefix, form)
        assert s[0].char_start == 0 and s[-1].char_end == len(doc(prefix).text)
        assert all(a.char_end == b.char_start for a, b in zip(s, s[1:], strict=False))
        assert [x.ordinal for x in s] == list(range(len(s)))


def test_toc_entries_do_not_start_sections() -> None:
    body = "x" * 3000
    html = (
        f"<div>Item 1A. Risk Factors</div><div>Item 7. Management's Discussion</div>"
        f"<div>Item 1A. Risk Factors</div><div>{body}</div>"
        f"<div>Item 7. Management's Discussion</div><div>{body}</div>"
    ).encode()
    s = detect_sections(normalize_html(html), "10-K")
    starts = {x.key: x.char_start for x in s}
    assert s[0].key == "cover" and starts["1A"] > 40 and length(s, "1A") > 3000
