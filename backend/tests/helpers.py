"""Shared test helpers (no fixtures)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from filing_analyst.config import Settings


def test_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "db_owner_url": "postgresql+psycopg://o:p@127.0.0.1:1/db",
        "db_app_url": "postgresql+psycopg://fa_app:x@127.0.0.1:1/db",
        "app_db_password": "x",
        "env": "test",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]


test_settings.__test__ = False  # type: ignore[attr-defined]


@asynccontextmanager
async def client_for(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
