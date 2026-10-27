"""search_documents: retrieval over public filings and the caller's team notes (RLS-scoped)."""

from pydantic import BaseModel, Field

from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult
from filing_analyst.retrieval.types import Filters, RetrievalQuery


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="What to look for, in words.")
    tickers: list[str] = Field(default=[], max_length=5, description="Limit to these tickers.")
    fiscal_years: list[int] = Field(default=[], max_length=5, description="Limit to these years.")
    include_notes: bool = Field(default=True, description="Also search the team's private notes.")
    k: int = Field(default=8, ge=1, le=12)


async def search_documents(ctx: ToolContext, a: SearchArgs) -> ToolResult:
    filters = Filters(
        tickers=frozenset(t.upper() for t in a.tickers),
        fiscal_years=frozenset(a.fiscal_years),
        include_notes=a.include_notes,
    )
    hits = await ctx.deps.retriever.search(RetrievalQuery(a.query, filters, a.k), ctx.principal)
    evidence = [Evidence("", h.ref, h.text, h.ref.source_kind) for h in hits]
    notes = sum(e.source_kind == "team_note" for e in evidence)
    return ToolResult(True, f"{len(hits)} passages ({notes} team notes)", evidence)


TOOL = Tool(
    "search_documents",
    "Search SEC filings (10-K/10-Q text and tables) and the team's notes. Returns passages.",
    SearchArgs,
    side_effect=False,
    run=search_documents,
)
