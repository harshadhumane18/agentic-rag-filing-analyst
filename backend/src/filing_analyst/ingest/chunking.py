"""Three chunking strategies over a normalized filing (all offsets point into doc.text).

fixed           naive baseline: 1,600-char windows, 200 overlap, over the whole document
section         paragraphs packed to <= 1,600 chars inside each section; contextual header
section_tables  like `section`, but tables become their own chunks + a summary chunk
"""

from dataclasses import dataclass
from typing import Literal

from filing_analyst.ingest.html import NormalizedDoc
from filing_analyst.ingest.sections import Section
from filing_analyst.ingest.tables import ParsedTable, render_table, table_summary

MAX_CHARS = 1_600
OVERLAP = 200
Strategy = Literal["fixed", "section", "section_tables"]
Kind = Literal["text", "table", "table_summary"]


@dataclass(frozen=True)
class DocMeta:
    company_ticker: str
    form: str
    fiscal_year: int
    fiscal_period: str
    title: str


@dataclass(frozen=True)
class ChunkDraft:
    strategy: Strategy
    ordinal: int
    kind: Kind
    text: str
    embed_text: str
    char_start: int
    char_end: int
    section_key: str | None
    table_ordinal: int | None


@dataclass(frozen=True)
class _Unit:
    text: str
    start: int  # offsets into doc.text
    end: int
    table: int | None  # table index if this unit is a table


def _units(
    doc: NormalizedDoc, tables: list[ParsedTable], lo: int = 0, hi: int | None = None
) -> list[_Unit]:
    hi = len(doc.text) if hi is None else hi
    out = []
    for b in doc.blocks:
        if b.char_end <= lo or b.char_start >= hi:
            continue
        if b.kind == "table" and b.table_index is not None:
            if lo <= b.char_start < hi:  # atomic: belongs to the section it starts in
                out.append(
                    _Unit(
                        render_table(tables[b.table_index]), b.char_start, b.char_end, b.table_index
                    )
                )
            continue
        # a paragraph straddling a section boundary (run-in heading) is trimmed to the section
        s, e = max(b.char_start, lo), min(b.char_end, hi)
        raw = doc.text[s:e]
        lead, text = len(raw) - len(raw.lstrip()), raw.strip()
        if text:
            out.append(_Unit(text, s + lead, s + lead + len(text), None))
    return out


def _split_long(u: _Unit) -> list[_Unit]:
    """Split one oversized unit on whitespace (text keeps exact offsets; tables keep their span)."""
    if len(u.text) <= MAX_CHARS:
        return [u]
    pieces, i = [], 0
    while i < len(u.text):
        j = min(len(u.text), i + MAX_CHARS)
        if j < len(u.text):
            cut = u.text.rfind(" ", i + MAX_CHARS // 2, j)
            j = cut if cut > i else j
        piece = u.text[i:j].strip()
        if piece:
            if u.table is None:
                lead = len(u.text[i:j]) - len(u.text[i:j].lstrip())
                pieces.append(
                    _Unit(piece, u.start + i + lead, u.start + i + lead + len(piece), None)
                )
            else:
                pieces.append(_Unit(piece, u.start, u.end, u.table))
        i = j
    return pieces


def _pack(units: list[_Unit]) -> list[tuple[str, int, int]]:
    chunks: list[tuple[str, int, int]] = []
    buf: list[_Unit] = []
    for u in (p for unit in units for p in _split_long(unit)):
        if buf and sum(len(b.text) + 2 for b in buf) + len(u.text) > MAX_CHARS:
            chunks.append(("\n\n".join(b.text for b in buf), buf[0].start, buf[-1].end))
            buf = []
        buf.append(u)
    if buf:
        chunks.append(("\n\n".join(b.text for b in buf), buf[0].start, buf[-1].end))
    return chunks


def _windows(units: list[_Unit]) -> list[tuple[str, int, int]]:
    """Fixed windows over the unit stream, mapped back to doc offsets."""
    stream: list[str] = []
    spans: list[tuple[int, int, _Unit]] = []
    pos = 0
    for u in units:
        if stream:
            pos += 2
        spans.append((pos, pos + len(u.text), u))
        stream.append(u.text)
        pos += len(u.text)
    text = "\n\n".join(stream)

    def to_doc(i: int, end: bool) -> int:
        for s, e, u in spans:
            if i <= e if end else i < e:
                if u.table is not None or i < s:
                    return u.end if end else u.start
                return u.start + (i - s)
        return spans[-1][2].end

    out, a = [], 0
    while a < len(text):
        b = min(len(text), a + MAX_CHARS)
        if b < len(text):
            cut = text.rfind(" ", a + MAX_CHARS // 2, b)
            b = cut if cut > a else b
        piece = text[a:b].strip()
        if piece:
            lead = len(text[a:b]) - len(text[a:b].lstrip())
            s_doc, e_doc = to_doc(a + lead, False), to_doc(a + lead + len(piece), True)
            out.append((piece, s_doc, max(e_doc, s_doc + 1)))
        if b >= len(text):
            break
        nxt = text.find(" ", max(a + 1, b - OVERLAP), b)
        a = nxt + 1 if nxt != -1 else b
    return out


def chunk_document(
    doc: NormalizedDoc, sections: list[Section], tables: list[ParsedTable], meta: DocMeta
) -> list[ChunkDraft]:
    drafts: list[ChunkDraft] = []

    def add(
        strategy: Strategy,
        kind: Kind,
        text: str,
        start: int,
        end: int,
        section: Section | None,
        table: int | None,
    ) -> None:
        if section is None:
            embed = text
        else:
            where = "Cover" if section.key == "cover" else f"Item {section.key} {section.title}"
            embed = (
                f"[{meta.company_ticker} {meta.form} FY{meta.fiscal_year} "
                f"{meta.fiscal_period} · {where}]\n{text}"
            )
        ordinal = sum(1 for d in drafts if d.strategy == strategy)
        drafts.append(
            ChunkDraft(
                strategy,
                ordinal,
                kind,
                text,
                embed,
                start,
                end,
                section.key if section else None,
                table,
            )
        )

    for text, s, e in _windows(_units(doc, tables)):
        add("fixed", "text", text, s, e, None, None)

    for sec in sections:
        units = _units(doc, tables, sec.char_start, sec.char_end)
        for text, s, e in _pack(units):
            add("section", "text", text, s, e, sec, None)

        data_tables = [u for u in units if u.table is not None and tables[u.table].rows]
        prose = [u for u in units if u.table is None or not tables[u.table].rows]
        for text, s, e in _pack(prose):
            add("section_tables", "text", text, s, e, sec, None)
        for u in data_tables:
            if u.table is None:
                continue
            t = tables[u.table]
            for piece in _table_pieces(t):
                add("section_tables", "table", piece, u.start, u.end, sec, u.table)
            add(
                "section_tables",
                "table_summary",
                table_summary(
                    t,
                    meta.company_ticker,
                    meta.form,
                    meta.fiscal_year,
                    None if sec.key == "cover" else sec.key,
                ),
                u.start,
                u.end,
                sec,
                u.table,
            )
    return drafts


def _table_pieces(t: ParsedTable) -> list[str]:
    """Rendered table split by rows to <= MAX_CHARS, repeating the heading lines."""
    lines = render_table(t).split("\n")
    head_n = (1 if t.caption else 0) + 1 + len(t.header)
    head, rows = lines[:head_n], lines[head_n:]
    pieces, buf = [], list(head)
    for r in rows:
        if len("\n".join([*buf, r])) > MAX_CHARS and len(buf) > len(head):
            pieces.append("\n".join(buf))
            buf = list(head)
        buf.append(r[: MAX_CHARS - len("\n".join(head)) - 1])
    pieces.append("\n".join(buf))
    return pieces
