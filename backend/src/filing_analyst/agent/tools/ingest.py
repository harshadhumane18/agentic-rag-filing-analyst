"""ingest_company: fetch and ingest a company that isn't in the corpus (side effect: approval).

The approval gate lives in the agent graph (Task 8); this tool only runs after approval. One
idempotency key per company means requests from different teams share a single job.
"""

from uuid import UUID

from pydantic import BaseModel, Field

from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult
from filing_analyst.ingest.version import PARSER_VERSION
from filing_analyst.jobs.queue import enqueue


class IngestArgs(BaseModel):
    ticker: str = Field(min_length=1, max_length=6, description="SEC ticker to ingest")


def ingest_key(cik: str) -> str:
    return f"company:{cik}:{PARSER_VERSION}"


async def enqueue_ingest(ctx: ToolContext, ticker: str) -> tuple[UUID | None, str]:
    """Queue ingestion as a public (team-less) job: SEC data is shared, so requests from any
    team for the same company resolve to the same job. Returns (job id, message)."""
    cov = await ctx.deps.coverage.resolve(ticker)
    if cov.status == "in_corpus":
        return None, f"{cov.ticker} is already in the corpus"
    if cov.status == "unknown" or cov.cik is None:
        return None, f"{ticker} is not an SEC registrant"
    job = await enqueue(
        ctx.deps.sm_app,
        kind="ingest_company",
        payload={"cik": cov.cik, "new_company": {"ticker": cov.ticker, "name": cov.name}},
        idempotency_key=ingest_key(cov.cik),
        tenant_id=None,
        requested_by=ctx.principal.user_id if ctx.principal else None,
    )
    return job, f"ingestion of {cov.ticker} started (job {job})"


async def ingest_company(ctx: ToolContext, a: IngestArgs) -> ToolResult:
    job, message = await enqueue_ingest(ctx, a.ticker)
    return ToolResult(
        job is not None or "already" in message, message, error=None if job else message
    )


TOOL = Tool(
    "ingest_company",
    "Add a company that isn't covered yet (needs human approval).",
    IngestArgs,
    side_effect=True,
    run=ingest_company,
)
