"""The provider kill switch (migration 0023), read with a short cache so a flip takes effect
within seconds and costs one tiny query per process every 10 s, not one per LLM call."""

import time
from collections.abc import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session


class ProviderSwitches:
    def __init__(
        self,
        sm: async_sessionmaker[AsyncSession],
        ttl_s: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sm, self._ttl, self._clock = sm, ttl_s, clock
        self._off: set[str] = set()
        self._read_at: float | None = None

    async def disabled(self) -> set[str]:
        now = self._clock()
        if self._read_at is None or now - self._read_at >= self._ttl:
            self._read_at = now  # a failed read is retried after the ttl too, not every call
            async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
                rows = await s.execute(
                    text("select provider from llm_provider_switches where disabled")
                )
                self._off = {r[0] for r in rows}
        return self._off
