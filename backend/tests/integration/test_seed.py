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


async def test_seed_creates_notes_and_jobs_idempotently(
    migrated_db: DbUrls, owner_engine: AsyncEngine, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    res = await seed(migrated_db.owner, PW, data_dir=tmp_path)
    assert res.notes == 3
    await seed(migrated_db.owner, PW, data_dir=tmp_path)
    assert await scalars(owner_engine, "select count(*) from notes") == [3]
    assert await scalars(owner_engine, "select count(*) from jobs where kind = 'ingest_note'") == [
        3
    ]
    assert len(list((tmp_path / "notes").rglob("*.txt"))) == 3


async def test_seeded_injection_note_is_flagged_after_ingestion(
    migrated_db: DbUrls, owner_engine: AsyncEngine, worker_sessionmaker, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    from typing import Any
    from uuid import UUID

    from sqlalchemy import text

    from filing_analyst.jobs.worker import JobContext
    from filing_analyst.notes.pipeline import NoteDeps, ingest_note
    from tests.embedders import HashEmbedder

    await seed(migrated_db.owner, PW, data_dir=tmp_path)
    async with owner_engine.connect() as c:
        jobs = (
            await c.execute(
                text("select id, payload, tenant_id from jobs where kind='ingest_note'")
            )
        ).all()

    async def progress(p: dict[str, Any]) -> None:
        return None

    deps = NoteDeps(worker_sessionmaker, HashEmbedder(), tmp_path)
    for j in jobs:
        await ingest_note(
            deps,
            JobContext(
                UUID(str(j.id)),
                "ingest_note",
                dict(j.payload),
                UUID(str(j.tenant_id)),
                None,
                1,
                progress,
            ),
        )
    flagged = await scalars(
        owner_engine, "select title from notes where injection_flagged order by 1"
    )
    assert len(flagged) == 1 and "JPM" in flagged[0]
    assert await scalars(owner_engine, "select count(*) from notes where status = 'ready'") == [3]
