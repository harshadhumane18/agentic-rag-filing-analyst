from hypothesis import given, settings
from hypothesis import strategies as st

from filing_analyst.ingest.chunking import MAX_CHARS, ChunkDraft, DocMeta, chunk_document
from filing_analyst.ingest.html import NormalizedDoc, normalize_html
from filing_analyst.ingest.sections import ORDER_10K, Section, detect_sections
from filing_analyst.ingest.tables import extract_table
from tests.unit.ingest.test_html import doc

META = DocMeta(
    company_ticker="AAPL", form="10-K", fiscal_year=2024, fiscal_period="FY", title="10-K"
)
NUM_TABLE = (
    "<table><tr><td></td><td>2024</td><td>2023</td></tr>"
    "<tr><td>Revenue</td><td>10</td><td>9</td></tr><tr><td>Costs</td><td>(4)</td><td>(3)</td></tr></table>"
)


def build(d: NormalizedDoc, form: str = "10-K") -> tuple[list[Section], list[ChunkDraft]]:
    sections = detect_sections(d, form)
    tables = []
    for b in d.blocks:
        if b.kind == "table":
            assert b.table_index is not None
            tables.append(
                extract_table(
                    d.tables[b.table_index], d.text[max(0, b.char_start - 300) : b.char_start]
                )
            )
    return sections, chunk_document(d, sections, tables, META)


@st.composite
def docs_with_sections(draw: st.DrawFn) -> NormalizedDoc:
    keys = sorted(
        draw(st.sets(st.sampled_from(ORDER_10K[:12]), min_size=1, max_size=6)), key=ORDER_10K.index
    )
    parts = []
    for k in keys:
        parts.append(f"<div>Item {k}. Title {k}</div>")
        for n in draw(st.lists(st.integers(1, 600), min_size=1, max_size=5)):
            parts.append("<div>" + " ".join(f"w{i}" for i in range(n)) + "</div>")
        if draw(st.booleans()):
            parts.append(NUM_TABLE)
    return normalize_html(("<html><body>" + "".join(parts) + "</body></html>").encode())


def test_all_three_strategies_present() -> None:
    _, chunks = build(doc("aapl_10k"))
    assert {c.strategy for c in chunks} == {"fixed", "section", "section_tables"}
    kinds = {c.kind for c in chunks if c.strategy == "section_tables"}
    assert kinds == {"text", "table", "table_summary"}


@settings(max_examples=40, deadline=None)
@given(docs_with_sections())
def test_section_chunks_never_cross_sections(d: NormalizedDoc) -> None:
    sections, chunks = build(d)
    for c in chunks:
        if c.strategy in ("section", "section_tables"):
            (sec,) = [s for s in sections if s.key == c.section_key]
            assert sec.char_start <= c.char_start and c.char_end <= sec.char_end


@settings(max_examples=40, deadline=None)
@given(docs_with_sections())
def test_chunks_cover_all_blocks_and_respect_size(d: NormalizedDoc) -> None:
    _, chunks = build(d)
    for strategy in ("fixed", "section", "section_tables"):
        cs = [c for c in chunks if c.strategy == strategy]
        for b in d.blocks:
            assert any(
                c.char_start <= b.char_start and b.char_end <= c.char_end for c in cs
            ) or any(c.char_start < b.char_end and b.char_start < c.char_end for c in cs), (
                strategy,
                b,
            )
        assert all(len(c.text) <= MAX_CHARS for c in cs if c.kind != "table_summary")
        assert [c.ordinal for c in cs] == list(range(len(cs)))
        assert all(0 <= c.char_start < c.char_end <= len(d.text) for c in cs)


def test_section_tables_removes_tables_from_text_and_adds_table_chunks() -> None:
    d = normalize_html(
        f"<html><body><div>Item 7. MD&amp;A</div><div>Intro text.</div>{NUM_TABLE}"
        "<div>After.</div></body></html>".encode()
    )
    _, chunks = build(d)
    st_chunks = [c for c in chunks if c.strategy == "section_tables"]
    assert all("Revenue" not in c.text for c in st_chunks if c.kind == "text")
    (table,) = [c for c in st_chunks if c.kind == "table"]
    assert "| Revenue | 10 | 9 |" in table.text and table.table_ordinal == 0
    (summary,) = [c for c in st_chunks if c.kind == "table_summary"]
    assert "Revenue; Costs" in summary.text
    section_text = " ".join(c.text for c in chunks if c.strategy == "section")
    assert "| Revenue | 10 | 9 |" in section_text and "[[TABLE" not in section_text


def test_embed_text_header_format() -> None:
    _, chunks = build(doc("aapl_10k"))
    c = next(c for c in chunks if c.strategy == "section" and c.section_key == "7")
    assert c.embed_text.startswith("[AAPL 10-K FY2024 FY · Item 7 Management")
    assert c.embed_text.endswith(c.text)
    f = next(c for c in chunks if c.strategy == "fixed")
    assert f.embed_text == f.text


def test_deterministic() -> None:
    assert build(doc("aapl_10q"), "10-Q")[1] == build(doc("aapl_10q"), "10-Q")[1]
