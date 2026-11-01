"""compare_sections: what changed in one company's filing section between two fiscal years."""

import difflib
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult
from filing_analyst.answers.schema import ChunkRef
from filing_analyst.db.tenant import tenant_session

MAX_PASSAGES = 10
SECTION = text(
    "select d.id, substr(d.text, s.char_start + 1, s.char_end - s.char_start) as body, "
    "s.char_start from sections s join documents d on d.id = s.document_id "
    "join companies c on c.cik = d.company_cik where c.ticker = :t and d.fiscal_year = :y "
    "and d.form = '10-K' and s.key = :k and d.source_kind = 'filing' limit 1"
)
COVERING_CHUNK = text(
    "select id from chunks where document_id = :d and strategy = 'section_tables' "
    "and char_start <= :o and char_end > :o order by char_start limit 1"
)
_PARA = re.compile(r"\n\s*\n")


class CompareArgs(BaseModel):
    ticker: str = Field(min_length=1, max_length=6)
    section_key: Literal["1", "1A", "7", "7A", "8"] = Field(description="10-K Item, e.g. 1A")
    year_a: int = Field(ge=2000, le=2100, description="Earlier fiscal year")
    year_b: int = Field(ge=2000, le=2100, description="Later fiscal year")


def _paragraphs(body: str, base: int) -> list[tuple[str, int]]:
    out, pos = [], 0
    for part in _PARA.split(body):
        start = body.find(part, pos)
        pos = start + len(part)
        if len(part.strip()) > 40:
            out.append((" ".join(part.split()), base + start))
    return out


async def compare_sections(ctx: ToolContext, a: CompareArgs) -> ToolResult:
    async with tenant_session(ctx.deps.sm_app, tenant_id=None, user_id=None) as s:
        rows = {}
        for y in (a.year_a, a.year_b):
            rows[y] = (
                await s.execute(SECTION, {"t": a.ticker.upper(), "y": y, "k": a.section_key})
            ).first()
        if any(r is None for r in rows.values()):
            missing = [y for y, r in rows.items() if r is None]
            return ToolResult(True, f"no 10-K Item {a.section_key} for {a.ticker} in {missing}")
        old, new = (_paragraphs(rows[y].body, rows[y].char_start) for y in (a.year_a, a.year_b))  # type: ignore[union-attr]
        sm = difflib.SequenceMatcher(a=[p for p, _ in old], b=[p for p, _ in new], autojunk=False)
        picks: list[tuple[str, str, int, UUID]] = []  # (label, text, offset, document)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op in ("insert", "replace"):
                label = "added" if op == "insert" else "changed"
                picks += [(label, p, off, rows[a.year_b].id) for p, off in new[j1:j2]]  # type: ignore[union-attr]
            if op == "delete":
                picks += [("removed", p, off, rows[a.year_a].id) for p, off in old[i1:i2]]  # type: ignore[union-attr]
        evidence = []
        for label, passage, off, doc in picks[:MAX_PASSAGES]:
            chunk = (await s.execute(COVERING_CHUNK, {"d": doc, "o": off})).scalar()
            if chunk is None:
                continue
            ref = ChunkRef(
                chunk_id=chunk,
                document_id=doc,
                char_start=off,
                char_end=off + len(passage),
                source_kind="filing",
            )
            evidence.append(Evidence("", ref, f"[{label}] {passage}", "filing"))
    counts = {k: sum(p[0] == k for p in picks) for k in ("added", "removed", "changed")}
    return ToolResult(True, f"{counts} (showing {len(evidence)})", evidence)


TOOL = Tool(
    "compare_sections",
    "Show what was added, removed or changed in a company's 10-K Item between two fiscal years.",
    CompareArgs,
    side_effect=False,
    run=compare_sections,
)
