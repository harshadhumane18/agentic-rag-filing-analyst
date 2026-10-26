"""Vector search (pgvector cosine) with metadata filters.

Filtered HNSW search can return fewer than k rows when the filter is selective; pgvector >= 0.8
iterative index scans keep scanning until k rows pass the filter (relaxed order, re-sorted here).
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from filing_analyst.retrieval.keyword import filter_clause
from filing_analyst.retrieval.types import RetrievalQuery

EF_SEARCH = 100


async def vector_search(
    s: AsyncSession, q: RetrievalQuery, query_vec: Sequence[float], strategy: str, limit: int
) -> list[tuple[UUID, float]]:
    await s.execute(text("set local hnsw.iterative_scan = relaxed_order"))
    await s.execute(text(f"set local hnsw.ef_search = {EF_SEARCH:d}"))
    where, params = filter_clause(q.filters)
    sql = text(
        "select id, embedding <=> cast(:v as vector) as dist from chunks "
        "where strategy = :strategy"
        + where  # noqa: S608 - fixed SQL fragments
        + " order by embedding <=> cast(:v as vector) limit :limit"
    )
    vec = "[" + ",".join(f"{x:.7g}" for x in query_vec) + "]"
    rows = (await s.execute(sql, {"v": vec, "strategy": strategy, "limit": limit, **params})).all()
    hits = sorted(((UUID(str(r.id)), 1.0 - float(r.dist)) for r in rows), key=lambda h: -h[1])
    return hits
