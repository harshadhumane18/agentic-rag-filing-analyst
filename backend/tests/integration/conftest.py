from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.api.app import create_app
from filing_analyst.auth.passwords import hash_password
from filing_analyst.auth.principal import (
    Principal,
    Role,
    get_principal,
    principal_session,
    require_role,
)
from tests.conftest import DbUrls
from tests.factories import add_member, make_tenant, make_user
from tests.helpers import client_for, test_settings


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


LOGIN = "/api/v1/auth/login"
PW = "s3cret-pass"


@dataclass(frozen=True)
class SeedUser:
    email: str
    password: str
    user_id: UUID


def build_app(db: DbUrls, **overrides: Any) -> FastAPI:
    app = create_app(test_settings(**{"db_app_url": db.app, "cookie_secure": False, **overrides}))

    @app.get("/probe/tenants")
    async def probe_tenants(request: Request, p: Principal = Depends(get_principal)) -> list[str]:
        async with principal_session(request, p) as s:
            return sorted(
                str(x) for x in (await s.execute(text("select slug from tenants"))).scalars()
            )

    @app.get("/probe/admin")
    async def probe_admin(p: Principal = Depends(require_role(Role.ADMIN))) -> dict[str, str]:
        return {"ok": "yes"}

    return app


@pytest.fixture
async def api(migrated_db: DbUrls) -> AsyncIterator[httpx.AsyncClient]:
    async with client_for(build_app(migrated_db)) as c:
        yield c


async def _user(owner_engine: AsyncEngine, email: str, teams: list[tuple[str, str]]) -> SeedUser:
    uid = await make_user(owner_engine, email, hash_password(PW))
    for slug, role in teams:
        tid = await make_tenant(owner_engine, slug)
        await add_member(owner_engine, uid, tid, role)
    return SeedUser(email, PW, uid)


@pytest.fixture
async def single(owner_engine: AsyncEngine) -> SeedUser:
    return await _user(owner_engine, "ada@northwind.test", [("northwind", "admin")])


@pytest.fixture
async def multi(owner_engine: AsyncEngine) -> SeedUser:
    return await _user(
        owner_engine, "mo@multi.test", [("northwind", "analyst"), ("contoso", "analyst")]
    )


@pytest.fixture
async def contoso_admin(owner_engine: AsyncEngine) -> SeedUser:
    return await _user(owner_engine, "grace@contoso.test", [("contoso", "admin")])


# --- ingestion pipeline deps (shared by pipeline and review-fix tests) ---
from filing_analyst.corpus.manifest import load_concepts as _load_concepts  # noqa: E402
from filing_analyst.corpus.manifest import load_corpus as _load_corpus  # noqa: E402
from filing_analyst.ingest.pipeline import Deps  # noqa: E402
from filing_analyst.sec.client import EdgarClient  # noqa: E402
from tests.embedders import HashEmbedder  # noqa: E402
from tests.unit.sec.test_client import UA, FakeTime  # noqa: E402

_CONFIG = __import__("pathlib").Path(__file__).resolve().parents[2] / "config"


@pytest.fixture
async def deps(worker_sessionmaker, tmp_path):  # type: ignore[no-untyped-def]
    t = FakeTime()
    edgar = EdgarClient(UA, 10.0, tmp_path, sleep=t.sleep, clock=t.clock)
    yield Deps(
        sm=worker_sessionmaker,
        edgar=edgar,
        embedder=HashEmbedder(),
        corpus=_load_corpus(_CONFIG / "corpus.yaml"),
        concepts=_load_concepts(_CONFIG / "concepts.yaml"),
    )
    await edgar.aclose()


@pytest.fixture
async def mini_corpus(deps):  # type: ignore[no-untyped-def]
    """Apple FY2024 10-K fixture ingested with all three strategies (HashEmbedder)."""
    import respx

    from filing_analyst.ingest.pipeline import ingest_filing
    from tests.integration.test_ingest_pipeline import AAPL_10K, ctx, filing_payload, mock_document

    with respx.mock:
        mock_document(AAPL_10K)
        await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
