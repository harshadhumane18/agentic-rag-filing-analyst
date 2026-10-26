"""Postgres-backed response cache. Callers must only use it for PUBLIC requests."""

import hashlib
import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.types import ChatRequest, ChatResponse


def cache_key(provider: str, model: str, req: ChatRequest) -> str:
    canonical = json.dumps(
        {"p": provider, "m": model, "r": req.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class LlmCache:
    def __init__(self, sm: async_sessionmaker[AsyncSession]) -> None:
        self._sm = sm

    async def get(self, key: str) -> ChatResponse | None:
        async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
            raw = (
                await s.execute(text("select response from llm_cache where key = :k"), {"k": key})
            ).scalar()
        if raw is None:
            return None
        return ChatResponse.model_validate(raw).model_copy(update={"cached": True})

    async def put(self, key: str, resp: ChatResponse) -> None:
        async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
            await s.execute(
                text(
                    "insert into llm_cache (key, provider, model, response) "
                    "values (:k, :p, :m, cast(:r as jsonb)) on conflict (key) do nothing"
                ),
                {
                    "k": key,
                    "p": resp.provider,
                    "m": resp.model,
                    "r": resp.model_copy(update={"cached": False}).model_dump_json(),
                },
            )
