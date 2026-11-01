from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from lxml import html as lxml_html

from filing_analyst.ingest.html import NormalizedDoc
from filing_analyst.ingest.tables import (
    ParsedTable,
    TableRow,
    extract_table,
    parse_number,
    render_table,
    table_summary,
)
from tests.unit.ingest.test_html import doc


@pytest.mark.parametrize(
    ("raw", "val"),
    [
        ("(1,234)", Decimal(-1234)),
        ("1,234.5", Decimal("1234.5")),
        ("—", Decimal(0)),
        ("-", Decimal(0)),
        ("$", None),
        ("", None),
        ("n/a", None),
        ("12%", Decimal(12)),
        ("$1,234", Decimal(1234)),
        ("(12.5)%", Decimal("-12.5")),
        ("Total", None),
    ],
)
def test_parse_number(raw: str, val: Decimal | None) -> None:
    assert parse_number(raw) == val


@given(
    st.decimals(
        min_value=-(10**12), max_value=10**12, places=2, allow_nan=False, allow_infinity=False
    )
)
def test_parse_number_roundtrips_formatted(d: Decimal) -> None:
    body = f"{abs(d):,.2f}"
    assert parse_number(f"({body})" if d < 0 else body) == d


def tables_with_context(d: NormalizedDoc):  # type: ignore[no-untyped-def]
    for b in d.blocks:
        if b.kind == "table":
            assert b.table_index is not None
            yield d.tables[b.table_index], d.text[max(0, b.char_start - 300) : b.char_start]


def row(t: ParsedTable, label: str) -> TableRow:
    return next(r for r in t.rows if r.label == label)


def test_aapl_income_statement_net_sales() -> None:
    hits = [
        t
        for t in (extract_table(el, ctx) for el, ctx in tables_with_context(doc("aapl_10k")))
        if any(r.label == "Total net sales" for r in t.rows)
    ]
    assert hits
    t = hits[0]
    assert t.scale == 1_000_000 and row(t, "Total net sales").cells[0].value == Decimal(391035)


def frag(html: str) -> ParsedTable:
    return extract_table(lxml_html.fragment_fromstring(html), "(In millions)")


def test_colspan_and_dollar_fragments_merge() -> None:
    t = frag(
        "<table><tr><td></td><td colspan='3'>2024</td><td colspan='3'>2023</td></tr>"
        "<tr><td>Net sales</td><td>$</td><td>1,000</td><td></td><td>$</td><td>(900</td><td>)</td></tr>"
        "<tr><td>Margin</td><td></td><td>40</td><td>%</td><td></td><td>38</td><td>%</td></tr></table>"
    )
    assert t.header == [["2024", "2023"]] and t.scale == 1_000_000
    assert [c.value for c in row(t, "Net sales").cells] == [Decimal(1000), Decimal(-900)]
    assert [c.raw for c in row(t, "Net sales").cells] == ["$1,000", "$(900)"]
    assert [c.value for c in row(t, "Margin").cells] == [Decimal(40), Decimal(38)]


def test_layout_table_has_no_rows() -> None:
    assert (
        frag(
            "<table><tr><td>Signature</td><td>Title</td></tr><tr><td>Tim</td><td>CEO</td></tr></table>"
        ).rows
        == []
    )


def test_render_and_summary_deterministic() -> None:
    t = frag(
        "<table><tr><td></td><td>2024</td><td>2023</td></tr>"
        "<tr><td>Revenue</td><td>10</td><td>9</td></tr><tr><td>Costs</td><td>(4)</td><td>(3)</td></tr></table>"
    )
    r = render_table(t)
    assert r == render_table(t) and "| Revenue | 10 | 9 |" in r and "scale: millions" in r
    s = table_summary(t, "AAPL", "10-K", 2024, "7")
    assert s == table_summary(t, "AAPL", "10-K", 2024, "7")
    assert "AAPL 10-K FY2024" in s and "Item 7" in s and "Revenue; Costs" in s and "millions" in s
