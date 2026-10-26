"""Financial tables → structured rows with parsed numbers, scale and a text rendering.

Filers split one visual number across cells ("$" | "1,234" | "" and "(900" | ")"), so cells
are merged into logical cells per row before parsing. Scale ("in millions") comes from the
table text or the text just before it.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from lxml.etree import _Element

_WS = re.compile(r"\s+")
_NUM = re.compile(r"^\(?-?\$?\s*\(?([\d,]*\.?\d+)\s*\)?\s*%?\)?$")
_DASHES = frozenset({"—", "-", "–", "−", "— —"})
_SCALES = (("billion", 1_000_000_000), ("million", 1_000_000), ("thousand", 1_000))
_SCALE_RE = re.compile(r"in\s+(billions|millions|thousands)", re.I)
_SUFFIX = frozenset({")", "%", ")%", "%)"})


@dataclass(frozen=True)
class Cell:
    raw: str
    value: Decimal | None


@dataclass(frozen=True)
class TableRow:
    label: str
    cells: list[Cell]


@dataclass(frozen=True)
class ParsedTable:
    caption: str | None
    header: list[list[str]]
    rows: list[TableRow]
    scale: int
    unit: str | None
    plain_text: str


def _clean(s: str) -> str:
    return _WS.sub(" ", s.replace("\xa0", " ")).strip()


def parse_number(cell: str) -> Decimal | None:
    s = _clean(cell)
    if s in _DASHES:
        return Decimal(0)
    m = _NUM.match(s)
    if not m or not any(ch.isdigit() for ch in s):
        return None
    try:
        value = Decimal(m.group(1).replace(",", ""))
    except InvalidOperation:
        return None
    negative = s.startswith("(") or s.startswith("-") or s.startswith("$(") or "(" in s[:3]
    return -value if negative else value


def _grid_row(tr: _Element) -> list[str]:
    cells: list[str] = []
    for td in tr.iter("td", "th"):
        text = _clean("".join(td.itertext()))
        span = int(td.get("colspan", "1") or "1") if (td.get("colspan") or "1").isdigit() else 1
        cells.append(text)
        cells.extend([""] * (span - 1))
    return cells


def _logical(cells: list[str]) -> list[str]:
    """Merge "$"/")"/"%" fragments into their numbers and drop empty spacer cells."""
    out: list[str] = []
    pending_prefix = ""
    for c in cells:
        if not c:
            continue
        if c == "$":
            pending_prefix = "$"
        elif c in _SUFFIX and out:
            out[-1] += c
        else:
            out.append(pending_prefix + c)
            pending_prefix = ""
    return out


def _is_numeric(s: str) -> bool:
    return parse_number(s) is not None and s not in _DASHES


def extract_table(el: _Element, context_text: str) -> ParsedTable:
    rows_raw = [_logical(_grid_row(tr)) for tr in el.iter("tr")]
    rows_raw = [r for r in rows_raw if r]
    plain = _clean(" ".join(" ".join(r) for r in rows_raw))
    scope = f"{context_text[-300:]} {plain}"
    scale = 1
    if m := _SCALE_RE.search(scope):
        scale = dict(_SCALES)[m.group(1).lower().rstrip("s")]
    unit = "USD" if "$" in plain or re.search(r"dollars", scope, re.I) else None
    if unit and re.search(r"except\s+per[\s-]share", scope, re.I):
        unit += "; per-share amounts unscaled"
    caption_lines = [ln for ln in context_text.split("\n\n") if ln.strip()]
    caption = caption_lines[-1].strip() if caption_lines and len(caption_lines[-1]) <= 200 else None

    numeric_cells = sum(_is_numeric(c) for r in rows_raw for c in r)
    if numeric_cells < 2:
        return ParsedTable(caption, [], [], scale, unit, plain)

    header: list[list[str]] = []
    body: list[TableRow] = []
    for r in rows_raw:
        has_label = not _is_numeric(r[0])
        values = r[1:] if has_label else r
        is_data = has_label and any(_is_numeric(v) for v in values)
        if not body and not is_data:  # leading rows without a labelled number are the header
            header.append(r)
            continue
        body.append(
            TableRow(
                label=r[0] if has_label else "", cells=[Cell(v, parse_number(v)) for v in values]
            )
        )
    return ParsedTable(caption, header, body, scale, unit, plain)


def _scale_word(scale: int) -> str:
    return {1_000_000_000: "billions", 1_000_000: "millions", 1_000: "thousands"}.get(
        scale, "units"
    )


def render_table(t: ParsedTable) -> str:
    if not t.rows:
        return t.plain_text
    lines = []
    if t.caption:
        lines.append(f"Table: {t.caption}")
    lines.append(f"(scale: {_scale_word(t.scale)}" + (f"; {t.unit})" if t.unit else ")"))
    lines += ["| " + " | ".join(h) + " |" for h in t.header]
    lines += ["| " + " | ".join([r.label, *(c.raw for c in r.cells)]) + " |" for r in t.rows]
    return "\n".join(lines)


def table_summary(
    t: ParsedTable, company: str, form: str, fiscal_year: int, section_key: str | None
) -> str:
    """Deterministic descriptor for retrieval (no LLM: quota + reproducibility)."""
    where = f"{company} {form} FY{fiscal_year}" + (f", Item {section_key}" if section_key else "")
    labels = "; ".join([r.label for r in t.rows if r.label][:15])
    columns = " | ".join(t.header[-1]) if t.header else ""
    parts = [f"Table in {where}"]
    if t.caption:
        parts.append(f"Caption: {t.caption}")
    parts.append(f"Rows: {labels}")
    if columns:
        parts.append(f"Columns: {columns}")
    parts.append(f"Values in {_scale_word(t.scale)}" + (f" ({t.unit})" if t.unit else ""))
    return ". ".join(parts) + "."
