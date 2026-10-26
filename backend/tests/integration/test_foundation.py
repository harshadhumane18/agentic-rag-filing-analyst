from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.api.app import create_app
from tests.conftest import DbUrls
from tests.db_helpers import one, scalar, scalars
from tests.helpers import client_for, test_settings


async def test_extensions_installed(owner_engine: AsyncEngine) -> None:
    names = await scalars(owner_engine, "select extname from pg_extension")
    assert {"vector", "citext"} <= set(names)


async def test_app_role_is_unprivileged(owner_engine: AsyncEngine) -> None:
    row = await one(
        owner_engine,
        "select rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
        "from pg_roles where rolname='fa_app'",
    )
    assert row == (False, False, False, False)


async def test_app_role_can_connect(app_engine: AsyncEngine) -> None:
    assert await scalar(app_engine, "select current_user") == "fa_app"


async def test_context_helpers_fail_closed(app_engine: AsyncEngine) -> None:
    assert await scalar(app_engine, "select app_tenant_id()") is None
    assert await scalar(app_engine, "select app_user_id()") is None


async def test_ready_ok(migrated_db: DbUrls) -> None:
    app = create_app(test_settings(db_app_url=migrated_db.app))
    async with client_for(app) as c:
        r = await c.get("/health/ready")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_ready_unavailable() -> None:
    app = create_app(test_settings(db_app_url="postgresql+psycopg://fa_app:x@127.0.0.1:1/db"))
    async with client_for(app) as c:
        r = await c.get("/health/ready")
    assert r.status_code == 503 and r.json()["error"]["code"] == "db_unavailable"
