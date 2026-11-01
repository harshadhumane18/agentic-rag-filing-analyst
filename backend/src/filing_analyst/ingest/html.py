"""Filing HTML (inline XBRL) → normalized text with block offsets, tables and DEI facts.

Blocks are leaf block-level elements; each <table> is one atomic block rendered as a
`[[TABLE n]]` placeholder (Task 7 renders tables). Hidden content (ix:header, display:none)
is dropped after DEI facts are read from it.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from lxml import html as lxml_html
from lxml.etree import _Element

BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "center",
        "dd",
        "div",
        "dl",
        "dt",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)
SKIP_TAGS = frozenset({"script", "style", "head", "title", "noscript", "ix:header"})
_WS = re.compile(r"\s+")
_HIDDEN = re.compile(r"display\s*:\s*none", re.I)
DEI_KEYS = (
    "DocumentType",
    "DocumentFiscalYearFocus",
    "DocumentFiscalPeriodFocus",
    "DocumentPeriodEndDate",
)


@dataclass(frozen=True)
class Block:
    kind: Literal["p", "heading", "table"]
    char_start: int
    char_end: int
    table_index: int | None = None
    in_table: bool = False


@dataclass
class NormalizedDoc:
    text: str
    blocks: list[Block]
    tables: list[_Element] = field(repr=False)
    dei: dict[str, str]


def _tag(el: _Element) -> str:
    return el.tag.lower() if isinstance(el.tag, str) else ""


def _hidden(el: _Element) -> bool:
    return _tag(el) in SKIP_TAGS or bool(_HIDDEN.search(el.get("style", "")))


def _clean(s: str) -> str:
    return _WS.sub(" ", s.replace("\xa0", " ")).strip()


LAYOUT_MAX_ROWS = 2
LAYOUT_MAX_CHARS = 200
_NUMBER = re.compile(r"\d[\d,]*\.?\d*")


def _text(el: _Element) -> str:
    return "".join(el.itertext())


def _is_layout_table(el: _Element) -> bool:
    rows = [r for r in el.iter("tr") if _clean(_text(r))]
    text = _clean(_text(el))
    numeric_cells = len(
        [c for c in el.iter("td", "th") if _NUMBER.fullmatch(_clean(_text(c)).strip("$()%"))]
    )
    return len(rows) <= LAYOUT_MAX_ROWS and len(text) <= LAYOUT_MAX_CHARS and numeric_cells < 2


_NO_GAP_AFTER = frozenset("$(€£[\"“'")
_NO_GAP_BEFORE = frozenset(")%,.;:]\"”'")


def _needs_gap(before: str, piece: str) -> bool:
    if not before or not piece or before[-1].isspace() or piece[0].isspace():
        return False
    return before[-1] not in _NO_GAP_AFTER and piece[0] not in _NO_GAP_BEFORE


def _extract_dei(root: _Element) -> dict[str, str]:
    dei: dict[str, str] = {}
    for el in root.iter():
        if _tag(el) in ("ix:nonnumeric", "ix:nonfraction"):
            name = el.get("name", "")
            key = name.split(":", 1)[-1]
            if name.startswith("dei:") and key in DEI_KEYS and key not in dei:
                dei[key] = _clean("".join(el.itertext()))
    return dei


class _Builder:
    def __init__(self) -> None:
        self.parts: list[str] = []
        self.blocks: list[Block] = []
        self.tables: list[_Element] = []
        self.pos = 0
        # Keyed by id() of lxml proxies: the element is stored too, keeping the proxy alive so
        # its id cannot be reused by another element (which silently dropped content before).
        self._contains_block: dict[int, tuple[_Element, bool]] = {}

    def contains_block(self, el: _Element) -> bool:
        hit = self._contains_block.get(id(el))
        if hit is None:
            value = _tag(el) in BLOCK_TAGS or any(
                self.contains_block(c) for c in el if not _hidden(c)
            )
            self._contains_block[id(el)] = hit = (el, value)
        return hit[1]

    def add(
        self, text: str, kind: Literal["p", "heading", "table"], table_index: int | None = None
    ) -> None:
        if self.parts:
            self.pos += 2  # "\n\n" separator
        start = self.pos
        self.parts.append(text)
        self.pos += len(text)
        self.blocks.append(Block(kind, start, self.pos, table_index, kind == "table"))

    def inline_text(self, el: _Element) -> str:
        out = [el.text or ""]
        for c in el:
            if not _hidden(c):
                piece = " " if _tag(c) == "br" else self.inline_text(c)
                # Adjacent styled spans render apart but carry no whitespace
                # ("FACTORS</span><span>The risks"); restore a gap at element boundaries.
                if _needs_gap("".join(out), piece):
                    out.append(" ")
                out.append(piece)
            out.append(c.tail or "")
        return "".join(out)

    def flush(self, buf: list[str]) -> None:
        text = _clean("".join(buf))
        if text:
            self.add(text, "p")
        buf.clear()

    def emit(self, el: _Element) -> None:
        if _hidden(el):
            return
        if _tag(el) == "table" and _is_layout_table(el):
            # 1-2 row, short tables are page layout (e.g. "ITEM 1." | "BUSINESS" headings),
            # not data: keep their text in the flow so headings stay detectable.
            self.flush([" ".join(_clean(_text(c)) for c in el.iter("td", "th"))])
            return
        if _tag(el) == "table":
            index = len(self.tables)
            self.tables.append(el)
            self.add(f"[[TABLE {index}]]", "table", index)
            return
        if not any(self.contains_block(c) for c in el if not _hidden(c)):
            self.flush([self.inline_text(el)])
            return
        buf = [el.text or ""]
        for child in el:
            if _hidden(child):
                buf.append(child.tail or "")
            elif self.contains_block(child):
                self.flush(buf)
                self.emit(child)
                buf.append(child.tail or "")
            else:
                piece = " " if _tag(child) == "br" else self.inline_text(child)
                if _needs_gap("".join(buf), piece):
                    buf.append(" ")
                buf.append(piece)
                buf.append(child.tail or "")
        self.flush(buf)


def normalize_html(raw: bytes) -> NormalizedDoc:
    root = lxml_html.fromstring(raw)
    dei = _extract_dei(root)
    body = root.find("body")
    builder = _Builder()
    builder.emit(body if body is not None else root)
    return NormalizedDoc(
        text="\n\n".join(builder.parts), blocks=builder.blocks, tables=builder.tables, dei=dei
    )
