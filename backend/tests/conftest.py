"""Shared DB fixtures: one pgvector Postgres container per test session, migrated to head."""

import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer

from filing_analyst.db.engine import make_engine, make_sessionmaker

pytest_plugins = ["tests.factories"]

PG_IMAGE = "pgvector/pgvector:0.8.6-pg16"
APP_PASSWORD = "app-test-pw"
WORKER_PASSWORD = "worker-test-pw"
BACKEND = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class DbUrls:
    owner: str
    app: str
    worker: str


@pytest.fixture(scope="session")
def pg_container() -> Iterator[PostgresContainer]:
    with PostgresContainer(
        PG_IMAGE, username="fa_owner", password="owner-test-pw", dbname="filing_analyst"
    ) as pg:
        yield pg


@pytest.fixture(scope="session")
def db_urls(pg_container: PostgresContainer) -> DbUrls:
    host, port = pg_container.get_container_host_ip(), pg_container.get_exposed_port(5432)
    base = f"{host}:{port}/filing_analyst"
    return DbUrls(
        owner=f"postgresql+psycopg://fa_owner:owner-test-pw@{base}",
        app=f"postgresql+psycopg://fa_app:{APP_PASSWORD}@{base}",
        worker=f"postgresql+psycopg://fa_worker:{WORKER_PASSWORD}@{base}",
    )


@pytest.fixture(scope="session")
def migrated_db(db_urls: DbUrls) -> DbUrls:
    os.environ["FA_DB_OWNER_URL"] = db_urls.owner
    os.environ["FA_APP_DB_PASSWORD"] = APP_PASSWORD
    os.environ["FA_WORKER_DB_PASSWORD"] = WORKER_PASSWORD
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")
    return db_urls


@pytest.fixture(scope="session")
async def owner_engine(migrated_db: DbUrls) -> AsyncIterator[AsyncEngine]:
    engine = make_engine(migrated_db.owner)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
async def app_engine(migrated_db: DbUrls) -> AsyncIterator[AsyncEngine]:
    engine = make_engine(migrated_db.app)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
async def worker_engine(migrated_db: DbUrls) -> AsyncIterator[AsyncEngine]:
    engine = make_engine(migrated_db.worker)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def worker_sessionmaker(worker_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return make_sessionmaker(worker_engine)


@pytest.fixture(scope="session")
def app_sessionmaker(app_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return make_sessionmaker(app_engine)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--record",
        action="store_true",
        default=False,
        help="live contract tests: write raw provider responses to tests/fixtures/llm",
    )
