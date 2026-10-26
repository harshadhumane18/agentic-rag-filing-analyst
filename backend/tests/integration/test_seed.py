import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.scripts.seed import seed
from tests.conftest import DbUrls
from tests.db_helpers import scalars
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, build_app

PW = "pw-123456"


async def snapshot(engine: AsyncEngine) -> tuple[list[str], list[str], list[str]]:
    return (
        await scalars(engine, "select slug::text from tenants order by 1"),
        await scalars(engine, "select email || password_hash from users order by 1"),
        await scalars(
            engine, "select user_id::text || tenant_id::text || role from memberships order by 1"
        ),
    )


async def test_seed_creates_expected_world(migrated_db: DbUrls) -> None:
    res = await seed(migrated_db.owner, PW)
    assert (res.tenants, res.users, res.memberships) == (2, 5, 6)


async def test_seed_is_idempotent(migrated_db: DbUrls, owner_engine: AsyncEngine) -> None:
    await seed(migrated_db.owner, PW)
    before = await snapshot(owner_engine)
    await seed(migrated_db.owner, PW)
    assert await snapshot(owner_engine) == before


async def test_seeded_users_can_log_in(migrated_db: DbUrls) -> None:
    await seed(migrated_db.owner, PW)
    async with client_for(build_app(migrated_db)) as c:
        r = await c.post(LOGIN, json={"email": "ada@northwind.test", "password": PW})
        assert r.status_code == 200 and r.json()["role"] == "admin"
        r = await c.post(LOGIN, json={"email": "mo@multi.test", "password": PW})
        assert r.json()["error"]["code"] == "team_required"


async def test_seed_rejects_short_password(migrated_db: DbUrls) -> None:
    with pytest.raises(ValueError):
        await seed(migrated_db.owner, "short")
