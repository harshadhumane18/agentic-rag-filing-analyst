"""Keyword search over chunks with Postgres full-text search, plus the shared filter clause.

Terms are ORed (a question's wording rarely all appears in one chunk); chunks containing every
term rank first, then ts_rank_cd over `chunks.tsv` (cover density, length-normalised). This is
keyword search, not literally BM25. Every call runs inside the caller's tenant_session, so RLS
limits results to public chunks plus the caller's own team notes.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from filing_analyst.retrieval.types import Filters, RetrievalQuery


def filter_clause(filters: Filters) -> tuple[str, dict[str, Any]]:
    """SQL conditions (ANDed) for chunk metadata filters. Team notes carry company and year but
    no form/period/section, so those three filters never exclude a matching note."""
    conds: list[str] = []
    params: dict[str, Any] = {}
    if filters.tickers:
        conds.append(
            "company_cik in (select cik from companies "
            "where ticker = any(cast(:f_tickers as citext[])))"
        )
        params["f_tickers"] = sorted(filters.tickers)
    if filters.fiscal_years:
        conds.append("fiscal_year = any(:f_years)")
        params["f_years"] = sorted(filters.fiscal_years)
    for name, column, values in (
        ("f_periods", "fiscal_period", filters.fiscal_periods),
        ("f_forms", "form", filters.forms),
        ("f_sections", "section_key", filters.section_keys),
    ):
        if values:
            conds.append(f"(source_kind = 'team_note' or {column} = any(:{name}))")
            params[name] = sorted(values)
    if not filters.include_notes:
        conds.append("source_kind = 'filing'")
    return (" and " + " and ".join(conds)) if conds else "", params


async def keyword_search(
    s: AsyncSession, q: RetrievalQuery, strategy: str, limit: int
) -> list[tuple[UUID, float]]:
    if not q.text.strip():
        return []
    where, params = filter_clause(q.filters)
    # ts_rank_cd(.., 32) is in [0, 1): chunks matching every term rank above partial matches
    sql = text(
        "select id, ts_rank_cd(tsv, any_q, 32) + case when tsv @@ all_q then 1 else 0 end "
        "as score from chunks, plainto_tsquery('english', :q) as all_q, "
        "cast(replace(cast(all_q as text), ' & ', ' | ') as tsquery) as any_q "
        "where strategy = :strategy and tsv @@ any_q"
        + where  # noqa: S608 - fixed SQL fragments
        + " order by score desc, id limit :limit"
    )
    rows = (
        await s.execute(sql, {"q": q.text, "strategy": strategy, "limit": limit, **params})
    ).all()
    return [(UUID(str(r.id)), float(r.score)) for r in rows]
