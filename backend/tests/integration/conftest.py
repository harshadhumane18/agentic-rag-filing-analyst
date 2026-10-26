from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@pytest.fixture(autouse=True)
async def clean_db(owner_engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with owner_engine.begin() as c:
        tables = (
            (
                await c.execute(
                    text(
                        "select tablename from pg_tables where schemaname='public' "
                        "and tablename <> 'alembic_version'"
                    )
                )
            )
            .scalars()
            .all()
        )
        if tables:
            await c.execute(text("truncate " + ", ".join(f'"{t}"' for t in tables) + " cascade"))
