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


def _grid_row(tr: _Element, *, repeat_spans: bool) -> list[str]:
    """Cells expanded by colspan; header rows repeat the text across the span so it can be
    projected onto whichever spanned column carries the data."""
    cells: list[str] = []
    for td in tr.iter("td", "th"):
        text = _clean("".join(td.itertext()))
        raw_span = td.get("colspan") or "1"
        span = int(raw_span) if raw_span.isdigit() and int(raw_span) > 0 else 1
        cells += [text] * span if repeat_spans else [text] + [""] * (span - 1)
    return cells


def _merge_fragments(cells: list[str]) -> list[str]:
    """Fold "$" into the next value and ")"/"%" into the previous one, keeping positions."""
    out = list(cells)
    for i, c in enumerate(out):
        if c == "$":
            j = next((k for k in range(i + 1, len(out)) if out[k]), None)
            if j is not None:
                out[j], out[i] = "$" + out[j], ""
        elif c in _SUFFIX:
            j = next((k for k in range(i - 1, -1, -1) if out[k]), None)
            if j is not None:
                out[j], out[i] = out[j] + c, ""
    return out


def _is_numeric(s: str) -> bool:
    return parse_number(s) is not None and s not in _DASHES


_SCALE_PATTERNS = (
    re.compile(r"(?:dollars|amounts|\$)\s+in\s+(billions|millions|thousands)", re.I),
    re.compile(r"\bin\s+(billions|millions|thousands)\b", re.I),
    re.compile(r"\b(billions|millions|thousands)\s+of\s+(?:u\.s\.\s+)?dollars", re.I),
)


def _scale(table_text: str, context: str) -> int:
    for scope in (table_text, context[-300:]):  # the table's own words win
        for pattern in _SCALE_PATTERNS:
            if m := pattern.search(scope):
                return dict(_SCALES)[m.group(1).lower().rstrip("s")]
    return 1


def extract_table(el: _Element, context_text: str) -> ParsedTable:
    trs = [tr for tr in el.iter("tr")]
    blank = [_merge_fragments(_grid_row(tr, repeat_spans=False)) for tr in trs]
    spread = [_merge_fragments(_grid_row(tr, repeat_spans=True)) for tr in trs]
    width = max((len(r) for r in blank), default=0)
    blank = [r + [""] * (width - len(r)) for r in blank]
    spread = [r + [""] * (width - len(r)) for r in spread]
    plain = _clean(" ".join(" ".join(c for c in r if c) for r in blank))
    scope = f"{context_text[-300:]} {plain}"
    scale = _scale(plain, context_text)
    unit = "USD" if "$" in plain or re.search(r"dollars", scope, re.I) else None
    if unit and re.search(r"except\s+per[\s-]share", scope, re.I):
        unit += "; per-share amounts unscaled"
    caption_lines = [ln for ln in context_text.split("\n\n") if ln.strip() and "[[TABLE" not in ln]
    caption = caption_lines[-1].strip() if caption_lines and len(caption_lines[-1]) <= 200 else None

    def is_data(r: list[str]) -> bool:
        return bool(r[0]) and not _is_numeric(r[0]) and any(_is_numeric(v) for v in r[1:])

    numeric_cells = sum(_is_numeric(c) for r in blank for c in r)
    if numeric_cells < 2 or width < 2:
        return ParsedTable(caption, [], [], scale, unit, plain)

    first_data = next((i for i, r in enumerate(blank) if is_data(r)), len(blank))
    body_rows = [r for r in blank[first_data:] if any(r)]
    # value columns = columns carrying data in any body row (spacer columns disappear,
    # empty cells inside a used column stay in place)
    cols = [c for c in range(1, width) if any(r[c] for r in body_rows)]
    head_rows = spread[:first_data]
    groups = _merge_complementary(cols, body_rows, head_rows)
    header = [[r[g[0]] for g in groups] for r in head_rows if any(r[g[0]] for g in groups)]
    rows = [
        TableRow(
            label=r[0] if not _is_numeric(r[0]) else "",
            cells=[_cell(next((r[c] for c in g if r[c]), "")) for g in groups],
        )
        for r in body_rows
    ]
    return ParsedTable(caption, header, rows, scale, unit, plain)


def _cell(raw: str) -> Cell:
    return Cell(raw, parse_number(raw) if raw else None)


def _merge_complementary(
    cols: list[int], body: list[list[str]], head: list[list[str]]
) -> list[list[int]]:
    """One logical column is often split in two physical ones ("$391,035" in one cell on some
    rows, "$" + "391,035" on others). Merge neighbours that never both hold a value in the same
    row and carry the same header text."""
    groups: list[list[int]] = []
    for c in cols:
        if groups:
            prev = groups[-1]
            disjoint = not any(r[c] and any(r[p] for p in prev) for r in body)
            same_head = all(r[c] == r[prev[-1]] or not r[c] or not r[prev[-1]] for r in head)
            if disjoint and same_head:
                prev.append(c)
                continue
        groups.append([c])
    return groups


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
    lines += ["| " + " | ".join(["", *h]) + " |" for h in t.header]
    lines += ["| " + " | ".join([r.label, *(c.raw for c in r.cells)]) + " |" for r in t.rows]
    return "\n".join(lines)


def table_summary(
    t: ParsedTable, company: str, form: str, fiscal_year: int, section_key: str | None
) -> str:
    """Deterministic descriptor for retrieval (no LLM: quota + reproducibility)."""
    where = f"{company} {form} FY{fiscal_year}" + (f", Item {section_key}" if section_key else "")
    labels = "; ".join([r.label for r in t.rows if r.label][:15])
    columns = " | ".join(c for c in t.header[-1] if c) if t.header else ""
    parts = [f"Table in {where}"]
    if t.caption:
        parts.append(f"Caption: {t.caption}")
    parts.append(f"Rows: {labels}")
    if columns:
        parts.append(f"Columns: {columns}")
    parts.append(f"Values in {_scale_word(t.scale)}" + (f" ({t.unit})" if t.unit else ""))
    return ". ".join(parts) + "."
