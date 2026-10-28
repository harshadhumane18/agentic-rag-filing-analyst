"""get_financial_fact: an exact XBRL value (the source of truth for numbers)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult
from filing_analyst.answers.schema import FactRefModel

Metric = Literal[
    "revenue",
    "net_income",
    "operating_income",
    "gross_profit",
    "eps_diluted",
    "total_assets",
    "total_liabilities",
    "stockholders_equity",
    "operating_cash_flow",
    "capex",
    "net_interest_income",
    "shares_outstanding",
]


class FactArgs(BaseModel):
    ticker: str = Field(min_length=1, max_length=6)
    metric: Metric
    fiscal_year: int = Field(ge=2000, le=2100)
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"] = "FY"
    basis: Literal["latest", "as_reported"] = Field(
        default="latest", description="latest = after restatements; as_reported = original filing"
    )


async def get_financial_fact(ctx: ToolContext, a: FactArgs) -> ToolResult:
    f = await ctx.deps.facts.lookup(
        a.ticker.upper(), a.metric, a.fiscal_year, a.fiscal_period, a.basis
    )
    if f is None:
        return ToolResult(
            True, f"no {a.metric} fact for {a.ticker} {a.fiscal_period} {a.fiscal_year}"
        )
    ref = FactRefModel(
        fact_id=UUID(f.fact_id),
        concept=f.concept,
        company_cik=f.company_cik,
        period_end=f.period_end,
        value=f.value,
        unit=f.unit,
        filing_accession=f.filing_accession,
        metric=a.metric,
        fiscal_year=f.fiscal_year,
        fiscal_period=f.fiscal_period,
    )
    body = (
        f"{a.ticker.upper()} {a.metric} ({f.concept}) {f.fiscal_period} FY{f.fiscal_year}, "
        f"period ending {f.period_end}: {f.value} {f.unit} ({a.basis}; filing "
        f"{f.filing_accession}, filed {f.filed})"
    )
    return ToolResult(True, "1 fact", [Evidence("", ref, body, "fact")])


TOOL = Tool(
    "get_financial_fact",
    "Look up an exact reported financial value (XBRL) for a company, metric and period.",
    FactArgs,
    side_effect=False,
    run=get_financial_fact,
)
