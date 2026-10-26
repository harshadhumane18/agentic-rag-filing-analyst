from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def scalar(engine: AsyncEngine, sql: str, **params: Any) -> Any:
    async with engine.connect() as c:
        return (await c.execute(text(sql), params)).scalar()


async def scalars(engine: AsyncEngine, sql: str, **params: Any) -> list[Any]:
    async with engine.connect() as c:
        return list((await c.execute(text(sql), params)).scalars())


async def one(engine: AsyncEngine, sql: str, **params: Any) -> tuple[Any, ...]:
    async with engine.connect() as c:
        return tuple((await c.execute(text(sql), params)).one())
