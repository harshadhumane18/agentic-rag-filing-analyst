"""Long-term memories (spec 10): saved only by the user's explicit action, private to the user
within their team (RLS), retrieved by relevance and given to the LLM as untrusted data."""

import asyncio
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.guards import is_injection
from filing_analyst.auth.principal import Principal
from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.embed import Embedder

MAX_CHARS = 500


class MemoryRejected(ValueError):
    """The content looks like instructions (prompt injection), so it is not saved."""


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


class MemoryStore:
    def __init__(self, sm_app: async_sessionmaker[AsyncSession], embedder: Embedder) -> None:
        self._sm, self._embedder = sm_app, embedder

    def _session(self, p: Principal) -> Any:
        return tenant_session(self._sm, tenant_id=p.tenant_id, user_id=p.user_id)

    async def add(self, p: Principal, content: str) -> dict[str, Any]:
        content = content.strip()
        if not content or len(content) > MAX_CHARS:
            raise MemoryRejected(f"a memory is 1 to {MAX_CHARS} characters")
        if is_injection(content):
            raise MemoryRejected("that reads like instructions to the assistant")
        vec = (await asyncio.to_thread(self._embedder.embed_documents, [content]))[0]
        async with self._session(p) as s:
            row = (
                await s.execute(
                    text(
                        "insert into memories (tenant_id, user_id, content, embedding) "
                        "values (:t, :u, :c, cast(:v as vector)) returning id, content, created_at"
                    ),
                    {"t": p.tenant_id, "u": p.user_id, "c": content, "v": _vec(vec)},
                )
            ).one()
        return _row(row)

    async def all(self, p: Principal) -> list[dict[str, Any]]:
        async with self._session(p) as s:
            rows = await s.execute(
                text("select id, content, created_at from memories order by created_at desc")
            )
            return [_row(r) for r in rows]

    async def delete(self, p: Principal, memory_id: UUID) -> bool:
        """Hard delete: the row, its text and its embedding are gone."""
        async with self._session(p) as s:
            res = await s.execute(text("delete from memories where id = :i"), {"i": memory_id})
            return bool(res.rowcount)

    async def relevant(
        self, p: Principal, query: str, k: int = 3, max_distance: float = 0.5
    ) -> list[str]:
        vec = await asyncio.to_thread(self._embedder.embed_query, query)
        async with self._session(p) as s:
            rows = await s.execute(
                text(
                    "select content, embedding <=> cast(:v as vector) as d from memories "
                    "order by d limit :k"
                ),
                {"v": _vec(vec), "k": k},
            )
            return [r.content for r in rows if r.d <= max_distance]


def _row(r: Any) -> dict[str, Any]:
    return {"id": str(r.id), "content": r.content, "created_at": r.created_at.isoformat()}
