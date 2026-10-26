"""Item section detection for 10-K / 10-Q.

1. Item / Part headings are found where a heading can start: at the start of a text block, or
   right after a sentence end inside a block (run-in headings such as
   "Item 1. Legal Proceedings. For a description ..."). 10-Q items are keyed by the current
   Part ("II-1A"). Tables of contents are HTML tables (atomic blocks), so their rows never
   become headings; when a key still appears more than once, the last occurrence followed by
   real content (>= 2,000 chars) wins.
2. Fallback for filers with cross-reference layouts (banks put MD&A first under a plain title):
   well-known section titles start the section when its Item heading is absent; the first
   occurrence followed by real content wins.
"""

import re
from dataclasses import dataclass

from filing_analyst.ingest.html import NormalizedDoc

HEAD_RE = re.compile(
    r"(?P<part>\bPART\s+(?P<pnum>II|I)\b)|(?P<item>\bITEM\s+(?P<num>\d{1,2}[A-C]?)\b\s*[.:\-–—]?\s*)",
    re.I,
)
MAX_HEADING = 200
MAX_RUNIN_TITLE = 100
MIN_BODY = 2_000

# Canonical order: real headings appear in this order; TOC rows and cross-references break it.
ORDER_10K = (
    "1",
    "1A",
    "1B",
    "1C",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "7A",
    "8",
    "9",
    "9A",
    "9B",
    "9C",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
)
ORDER_10Q = ("I-1", "I-2", "I-3", "I-4", "II-1", "II-1A", "II-2", "II-3", "II-4", "II-5", "II-6")
KEYS_10K = frozenset(ORDER_10K)
KEYS_10Q = frozenset(ORDER_10Q)
_MDA = (
    "management's discussion and analysis",
    "management’s discussion and analysis",
    "the following is management's discussion and analysis",
    "the following is management’s discussion and analysis",
)
# Title fallbacks (lower-case prefixes), used only when the Item heading was not found.
TITLE_FALLBACK = {
    "10-K": {
        "1A": ("risk factors",),
        "7": _MDA,
        "8": ("financial statements and supplementary data",),
    },
    "10-Q": {
        "I-2": _MDA,
        "I-1": (
            "consolidated financial statements",
            "consolidated statements of income",
            "condensed consolidated financial statements",
            "condensed consolidated statements of operations",
            "consolidated statements of operations",
        ),
    },
}


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    char_start: int
    char_end: int
    ordinal: int


@dataclass(frozen=True)
class _Candidate:
    key: str
    title: str
    start: int
    fallback: bool = False


def _base_form(form: str) -> str:
    return "10-Q" if form.startswith("10-Q") else "10-K"


def _heading_position_ok(line: str, m: re.Match[str]) -> bool:
    if m.start() == 0:
        return True
    # inside a block: must follow a sentence end and look like a heading (capitalized)
    before = line[: m.start()].rstrip()
    return bool(before) and before[-1] in ".:;)" and m.group(0)[:1].isupper()


def _looks_like_heading(line: str, m: re.Match[str], title: str) -> bool:
    """Standalone short blocks are headings; run-in matches need heading styling."""
    near = line[max(0, m.start() - 3) : m.start()] + line[m.end() : m.end() + 30]
    if any(q in near for q in ('"', "“", "”")):
        return False  # quoted → a cross-reference ("see “Item 1A. Risk Factors”"), not a heading
    if m.start() == 0 and len(line) <= MAX_HEADING:
        return True
    if m.group(0)[:4].isupper():  # "ITEM 1A." in caps
        return True
    words = [w for w in re.findall(r"[A-Za-z’']+", title) if len(w) > 3]
    return bool(words) and sum(w[0].isupper() for w in words) / len(words) >= 0.6


def _title(line: str, m: re.Match[str], next_line: str | None) -> str:
    rest = line[m.end() :]
    if m.start() == 0 and len(line) <= MAX_HEADING:
        title = rest.strip()
    else:
        cut = re.search(r"\.(\s|$)", rest)
        title = rest[: cut.start()] if cut else rest
        title = title.strip() if len(title) <= MAX_RUNIN_TITLE else ""
    if not title and next_line is not None and len(next_line) <= 120:
        title = next_line
    return title.rstrip(".").strip()


def detect_sections(doc: NormalizedDoc, form: str) -> list[Section]:
    base = _base_form(form)
    valid = KEYS_10Q if base == "10-Q" else KEYS_10K
    lines = [
        (b.char_start, doc.text[b.char_start : b.char_end]) for b in doc.blocks if b.kind != "table"
    ]
    candidates: list[_Candidate] = []
    part = "I"
    for i, (start, line) in enumerate(lines):
        for m in HEAD_RE.finditer(line):
            if not _heading_position_ok(line, m):
                continue
            if m.group("part"):
                part = "II" if m.group("pnum").upper() == "II" else "I"
                continue
            num = m.group("num").upper()
            key = f"{part}-{num}" if base == "10-Q" else num
            nxt = lines[i + 1][1] if i + 1 < len(lines) else None
            title = _title(line, m, nxt)
            if key in valid and _looks_like_heading(line, m, title):
                candidates.append(_Candidate(key, title, start + m.start()))

    order = ORDER_10Q if base == "10-Q" else ORDER_10K
    chosen = _ordered_sequence(candidates, order, len(doc.text))
    found = {c.key for c in chosen}
    fallback: list[_Candidate] = []
    for key, prefixes in TITLE_FALLBACK[base].items():
        if key not in found:
            fallback += [
                _Candidate(key, line[:120].rstrip("."), start, fallback=True)
                for start, line in lines
                if line.lower().startswith(prefixes)
            ]
    if fallback:
        chosen = sorted(
            chosen + _pick_fallbacks(chosen, fallback, len(doc.text)), key=lambda c: c.start
        )
    sections: list[Section] = []
    first = chosen[0].start if chosen else len(doc.text)
    if first > 0:
        sections.append(Section("cover", "Cover", 0, first, 0))
    for i, c in enumerate(chosen):
        end = chosen[i + 1].start if i + 1 < len(chosen) else len(doc.text)
        sections.append(Section(c.key, c.title, c.start, end, len(sections)))
    return sections


def _ordered_sequence(
    cands: list[_Candidate], order: tuple[str, ...], text_len: int
) -> list[_Candidate]:
    """Best subsequence whose keys strictly follow canonical order.

    Score, compared lexicographically: number of sections, sections followed by real content
    (>= MIN_BODY chars), sections with a title, then later positions (a real heading after a
    non-table table of contents beats the TOC line). O(n²) over candidates.
    """
    rank = {k: i for i, k in enumerate(order)}
    cs = sorted(cands, key=lambda c: c.start)
    n = len(cs)
    if n == 0:
        return []
    # best[i] = (score, prev) for the best sequence ending at i; "gap" counts toward c[i]'s
    # predecessor, so substantial-ness is scored when the next element is attached.
    best: list[tuple[tuple[int, int, int, int], int]] = []
    for i, c in enumerate(cs):
        own = (1, 0, int(bool(c.title)), c.start)
        score, prev = own, -1
        for j in range(i):
            if rank[cs[j].key] < rank[c.key]:
                s_j = best[j][0]
                sub = int(c.start - cs[j].start >= MIN_BODY)
                cand = (s_j[0] + 1, s_j[1] + sub, s_j[2] + own[2], s_j[3] + own[3])
                if cand > score:
                    score, prev = cand, j
        best.append((score, prev))

    def final(i: int) -> tuple[int, int, int, int]:
        s_i = best[i][0]
        return (s_i[0], s_i[1] + int(text_len - cs[i].start >= MIN_BODY), s_i[2], s_i[3])

    i = max(range(n), key=final)
    seq: list[_Candidate] = []
    while i != -1:
        seq.append(cs[i])
        i = best[i][1]
    return seq[::-1]


def _pick_fallbacks(
    chosen: list[_Candidate], fallback: list[_Candidate], text_len: int
) -> list[_Candidate]:
    """For each missing key, the first title match followed by real content wins."""
    starts = sorted(c.start for c in chosen) + [text_len]
    picked: dict[str, _Candidate] = {}
    for c in sorted(fallback, key=lambda c: c.start):
        nxt = min((s for s in starts if s > c.start), default=text_len)
        if c.key not in picked and nxt - c.start >= MIN_BODY:
            picked[c.key] = c
    return list(picked.values())
