from functools import cache

from filing_analyst.ingest.html import NormalizedDoc, normalize_html
from tests.fixtures_util import filing_html

FIXTURES = ("aapl_10k", "aapl_10q", "wmt_10k", "jpm_10q")


@cache
def doc(prefix: str) -> NormalizedDoc:
    return normalize_html(filing_html(prefix))


def test_offsets_invariant_on_fixture_filings() -> None:
    for prefix in FIXTURES:
        d = doc(prefix)
        assert d.blocks and d.text
        for b in d.blocks:
            assert d.text[b.char_start : b.char_end].strip() == d.text[b.char_start : b.char_end]
            assert b.char_end > b.char_start
        tables = [b for b in d.blocks if b.kind == "table"]
        assert [b.table_index for b in tables] == list(range(len(d.tables)))
        assert all(
            d.text[b.char_start : b.char_end] == f"[[TABLE {b.table_index}]]" for b in tables
        )


def test_hidden_xbrl_header_text_removed() -> None:
    d = doc("aapl_10k")
    assert "DocumentFiscalYearFocus" not in d.text and "xbrli:" not in d.text
    assert "\xa0" not in d.text and "  " not in d.text


def test_dei_extracted_aapl_10k() -> None:
    dei = doc("aapl_10k").dei
    assert dei["DocumentFiscalYearFocus"] == "2024" and dei["DocumentFiscalPeriodFocus"] == "FY"
    assert dei["DocumentType"] == "10-K"


def test_dei_extracted_10q() -> None:
    assert doc("aapl_10q").dei["DocumentFiscalPeriodFocus"] == "Q1"


def test_simple_html_blocks() -> None:
    data = (
        b"<table>"
        + b"".join(b"<tr><td>Row</td><td>%d</td><td>%d</td></tr>" % (i, i) for i in range(3))
        + b"</table>"
    )
    d = normalize_html(
        b"<html><body><div>Hello&nbsp;<b>world</b></div><p style='display:none'>x</p>"
        + data
        + b"<div><div>A</div>tail</div></body></html>"
    )
    assert d.text == "Hello world\n\n[[TABLE 0]]\n\nA\n\ntail"
    assert [b.kind for b in d.blocks] == ["p", "table", "p", "p"]


def test_layout_table_is_flattened_into_text() -> None:
    d = normalize_html(
        b"<html><body><table><tr><td>ITEM&#160;1.</td><td>BUSINESS</td></tr></table>"
        b"<div>Body</div></body></html>"
    )
    assert d.text == "ITEM 1. BUSINESS\n\nBody" and d.tables == []
