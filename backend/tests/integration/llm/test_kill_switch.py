"""The provider kill switch (M11 11.5): an operator's SQL flip is seen by the app role."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from filing_analyst.llm.switches import ProviderSwitches


async def test_a_flipped_switch_is_read_by_the_app(
    clean_db: None, owner_engine: AsyncEngine, app_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    now = [0.0]
    sw = ProviderSwitches(app_sessionmaker, clock=lambda: now[0])
    assert await sw.disabled() == set()
    async with owner_engine.begin() as c:
        await c.execute(
            text(
                "insert into llm_provider_switches (provider, disabled, reason) values "
                "('groq', true, 'quota'), ('gemini', false, null)"
            )
        )
    assert await sw.disabled() == set()  # cached for 10 s
    now[0] = 10.0
    assert await sw.disabled() == {"groq"}


async def test_the_app_cannot_flip_it(
    clean_db: None, app_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with app_sessionmaker() as s:
        with pytest.raises(ProgrammingError, match="permission denied"):
            await s.execute(text("insert into llm_provider_switches (provider) values ('groq')"))
