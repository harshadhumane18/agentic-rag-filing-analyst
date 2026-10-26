from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.jobs.queue import enqueue
from tests.conftest import DbUrls
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, SeedUser, build_app

SM = async_sessionmaker[AsyncSession]


async def test_jobs_visible_own_and_public_without_payload(
    migrated_db: DbUrls,
    worker_sessionmaker: SM,
    app_sessionmaker: SM,
    single: SeedUser,
    contoso_admin: SeedUser,
) -> None:
    async with client_for(build_app(migrated_db)) as a, client_for(build_app(migrated_db)) as b:
        await a.post(LOGIN, json={"email": single.email, "password": single.password})
        await b.post(LOGIN, json={"email": contoso_admin.email, "password": contoso_admin.password})
        tb = (await b.get("/api/v1/auth/me")).json()["team"]["id"]
        pub = await enqueue(
            worker_sessionmaker,
            kind="ingest_company",
            payload={"cik": "secret-ish"},
            idempotency_key="pub",
        )
        other = await enqueue(
            app_sessionmaker,
            kind="ingest_note",
            payload={"note_id": "x"},
            idempotency_key="b",
            tenant_id=__import__("uuid").UUID(tb),
        )
        listed = (await a.get("/api/v1/jobs")).json()
        assert [j["id"] for j in listed] == [str(pub)]
        assert set(listed[0]) == {
            "id",
            "kind",
            "status",
            "attempts",
            "progress",
            "error",
            "created_at",
            "updated_at",
        }
        assert (await a.get(f"/api/v1/jobs/{other}")).status_code == 404
        assert (await a.get(f"/api/v1/jobs/{pub}")).json()["kind"] == "ingest_company"
        assert (await a.get("/api/v1/jobs?status=done")).json() == []
        assert (await a.get("/api/v1/jobs?kind=ingest_company")).json()[0]["id"] == str(pub)


async def test_jobs_require_auth(migrated_db: DbUrls) -> None:
    async with client_for(build_app(migrated_db)) as c:
        assert (await c.get("/api/v1/jobs")).status_code == 401
