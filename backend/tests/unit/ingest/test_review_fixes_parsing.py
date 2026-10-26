"""M1 review fixes: table columns (#4), scale (#5), captions, "$" spacing, section overlap (#9)."""

from decimal import Decimal

from lxml import html as lxml_html

from filing_analyst.ingest.chunking import DocMeta, chunk_document
from filing_analyst.ingest.html import normalize_html
from filing_analyst.ingest.sections import detect_sections
from filing_analyst.ingest.tables import extract_table
from tests.unit.ingest.test_html import doc
from tests.unit.ingest.test_tables import tables_with_context


def frag(html: str, context: str = "") -> object:
    return extract_table(lxml_html.fragment_fromstring(html), context)


def test_empty_cells_keep_column_positions() -> None:
    t = frag(
        "<table><tr><td></td><td>Shares</td><td>Price</td><td>Amount</td></tr>"
        "<tr><td>October</td><td>10</td><td>$</td><td>150</td><td>$</td><td>1,500</td></tr>"
        "<tr><td>Total</td><td>30</td><td></td><td></td><td>$</td><td>4,600</td></tr></table>"
    )
    total = next(r for r in t.rows if r.label == "Total")  # type: ignore[attr-defined]
    assert [c.value for c in total.cells] == [Decimal(30), None, Decimal(4600)]


def test_fixture_rows_have_consistent_widths() -> None:
    for prefix in ("aapl_10k", "wmt_10k"):
        bad = total = 0
        for el, ctx in tables_with_context(doc(prefix)):
            t = extract_table(el, ctx)
            widths = {len(r.cells) for r in t.rows}
            total += len(t.rows)
            bad += sum(1 for r in t.rows if len(r.cells) != max(widths, default=0))
        assert bad / max(total, 1) < 0.02, (prefix, bad, total)


def test_scale_variants() -> None:
    body = "<table><tr><td>Revenue</td><td>10</td><td>9</td></tr></table>"
    assert frag(body, "(Millions of dollars)").scale == 1_000_000  # type: ignore[attr-defined]
    assert frag(body, "(Shares in thousands, dollars in millions)").scale == 1_000_000  # type: ignore[attr-defined]
    assert (
        frag(body.replace("Revenue", "Revenue (in billions)"), "(in millions)").scale
        == 1_000_000_000
    )  # type: ignore[attr-defined]


def test_caption_is_never_a_table_placeholder() -> None:
    for el, ctx in tables_with_context(doc("jpm_10q")):
        cap = extract_table(el, ctx).caption
        assert cap is None or "[[TABLE" not in cap


def test_dollar_sign_stays_attached() -> None:
    d = normalize_html(
        b"<html><body><div>Revenue was $<ix:nonFraction>7.7</ix:nonFraction> billion"
        b" (<span>12</span>%).</div></body></html>"
    )
    assert "$7.7 billion" in d.text and "(12" in d.text


def test_mid_paragraph_heading_text_is_in_section_chunks() -> None:
    body = "z" * 2500
    d = normalize_html(
        (
            f"<html><body><div>Intro. Item 1A. Risk Factors. Supply risk first sentence.</div>"
            f"<div>{body}</div><div>Item 7. Management's Discussion</div><div>{body}</div>"
            "</body></html>"
        ).encode()
    )
    sections = detect_sections(d, "10-K")
    chunks = chunk_document(d, sections, [], DocMeta("X", "10-K", 2024, "FY", "t"))
    for strategy in ("section", "section_tables"):
        text = " ".join(c.text for c in chunks if c.strategy == strategy and c.section_key == "1A")
        assert "Supply risk first sentence" in text, strategy
