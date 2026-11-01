import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session

SM = async_sessionmaker[AsyncSession]
RUN = (
    "insert into eval_runs (tier, pipeline, config_hash, config, golden_version, golden_hash, "
    "pins, status) values ('smoke', 'naive', 'h', '{}', 'v1', 'g', '{}', 'running') returning id"
)


async def test_app_role_cannot_create_runs(app_sessionmaker: SM) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
            await s.execute(text(RUN))


async def test_worker_writes_results_unique_per_question_and_cascades(
    worker_sessionmaker: SM,
) -> None:
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        run_id = (await s.execute(text(RUN))).scalar_one()
        await s.execute(
            text(
                "insert into eval_results (run_id, question_id, status, output, scores) "
                "values (:r, 'lookup-001', 'scored', '{}', '{}')"
            ),
            {"r": run_id},
        )
    with pytest.raises(IntegrityError):
        async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
            await s.execute(
                text(
                    "insert into eval_results (run_id, question_id, status, output, scores) "
                    "values (:r, 'lookup-001', 'scored', '{}', '{}')"
                ),
                {"r": run_id},
            )
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await s.execute(text("delete from eval_runs where id = :r"), {"r": run_id})
        assert (await s.execute(text("select count(*) from eval_results"))).scalar() == 0


async def test_app_role_reads_runs(worker_sessionmaker: SM, app_sessionmaker: SM) -> None:
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await s.execute(text(RUN))
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        assert (await s.execute(text("select count(*) from eval_runs"))).scalar() == 1
