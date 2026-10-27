"""ingest_company: fetch and ingest a company that isn't in the corpus (side effect: approval).

The approval gate lives in the agent graph (Task 8); this tool only runs after approval. One
idempotency key per company means requests from different teams share a single job.
"""

from pydantic import BaseModel, Field

from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult
from filing_analyst.ingest.version import PARSER_VERSION
from filing_analyst.jobs.queue import enqueue


class IngestArgs(BaseModel):
    ticker: str = Field(min_length=1, max_length=6, description="SEC ticker to ingest")


def ingest_key(cik: str) -> str:
    return f"company:{cik}:{PARSER_VERSION}"


async def ingest_company(ctx: ToolContext, a: IngestArgs) -> ToolResult:
    cov = await ctx.deps.coverage.resolve(a.ticker)
    if cov.status == "in_corpus":
        return ToolResult(True, f"{cov.ticker} is already in the corpus")
    if cov.status == "unknown" or cov.cik is None:
        return ToolResult(False, "", error=f"{a.ticker} is not an SEC registrant")
    job = await enqueue(
        ctx.deps.sm_app,
        kind="ingest_company",
        payload={"cik": cov.cik, "new_company": {"ticker": cov.ticker, "name": cov.name}},
        idempotency_key=ingest_key(cov.cik),
        tenant_id=ctx.principal.tenant_id if ctx.principal else None,
        requested_by=ctx.principal.user_id if ctx.principal else None,
    )
    return ToolResult(True, f"ingestion of {cov.ticker} started (job {job})")


TOOL = Tool(
    "ingest_company",
    "Add a company that isn't covered yet (needs human approval).",
    IngestArgs,
    side_effect=True,
    run=ingest_company,
)
