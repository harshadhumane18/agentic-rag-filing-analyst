"""Async engine and session factories (psycopg 3)."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def make_engine(
    url: str, *, pool_size: int = 5, application_name: str = "fa", pool_timeout: float = 30
) -> AsyncEngine:
    """`application_name` labels the connections in pg_stat_activity (fa-api, fa-worker, ...)."""
    return create_async_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,  # bound values (questions, notes, emails) never reach error logs
        pool_size=pool_size,
        max_overflow=0 if pool_size <= 2 else 10,
        pool_timeout=pool_timeout,
        connect_args={"connect_timeout": 3, "application_name": application_name},
    )


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
