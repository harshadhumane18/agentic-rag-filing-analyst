import asyncio
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.jobs.queue import JobQueue, enqueue
from filing_analyst.jobs.worker import JobContext, Worker
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]
Worlds = tuple[TenantWorld, TenantWorld]


async def status(sm: SM, job_id: UUID, tenant_id: UUID | None = None) -> tuple[str, int]:
    async with tenant_session(sm, tenant_id=tenant_id, user_id=None) as s:
        row = (
            await s.execute(text("select status, attempts from jobs where id = :i"), {"i": job_id})
        ).one()
    return row.status, row.attempts


async def test_enqueue_is_idempotent_by_key(worker_sessionmaker: SM) -> None:
    a = await enqueue(worker_sessionmaker, kind="k", payload={"x": 1}, idempotency_key="same")
    b = await enqueue(worker_sessionmaker, kind="k", payload={"x": 2}, idempotency_key="same")
    assert a == b


async def test_two_workers_never_claim_same_job(worker_sessionmaker: SM) -> None:
    ids = {
        await enqueue(worker_sessionmaker, kind="k", payload={}, idempotency_key=f"j{i}")
        for i in range(20)
    }
    q = JobQueue(worker_sessionmaker)

    async def drain(name: str) -> list[UUID]:
        got = []
        while (job := await q.claim(name, ["k"], 60)) is not None:
            got.append(job.id)
        return got

    a, b = await asyncio.gather(drain("w1"), drain("w2"))
    assert not set(a) & set(b) and set(a) | set(b) == ids


async def test_failure_requeues_with_backoff_then_fails_after_max(
    worker_sessionmaker: SM, owner_engine: AsyncEngine
) -> None:
    owner = owner_engine
    jid = await enqueue(
        worker_sessionmaker, kind="k", payload={}, idempotency_key="f", max_attempts=2
    )
    q = JobQueue(worker_sessionmaker)
    job = await q.claim("w", ["k"], 60)
    assert job is not None and await q.fail(job.id, "w", "boom", retry_in_s=3600) == "queued"
    assert await q.claim("w", ["k"], 60) is None  # backoff: not runnable yet
    await _make_runnable(owner, jid)
    job = await q.claim("w", ["k"], 60)
    assert job is not None and await q.fail(job.id, "w", "boom again", retry_in_s=0) == "failed"
    assert await status(worker_sessionmaker, jid) == ("failed", 2)


async def _make_runnable(owner: AsyncEngine, jid: UUID) -> None:
    async with owner.begin() as c:  # no app role may move run_after; the owner can
        await c.execute(text("update jobs set run_after = now() where id = :i"), {"i": jid})


async def test_expired_lease_is_reaped_and_reclaimed(
    worker_sessionmaker: SM, owner_engine: AsyncEngine
) -> None:
    jid = await enqueue(worker_sessionmaker, kind="k", payload={}, idempotency_key="lease")
    q = JobQueue(worker_sessionmaker)
    assert (await q.claim("dead-worker", ["k"], 600)) is not None
    async with owner_engine.begin() as c:
        await c.execute(
            text("update jobs set lease_until = now() - interval '1 second' where id = :i"),
            {"i": jid},
        )
    assert await q.reap() == 1
    job = await q.claim("w2", ["k"], 600)
    assert job is not None and job.id == jid and job.attempts == 2
    assert await q.complete(jid, "dead-worker") is False  # old worker lost the lease
    assert await q.complete(jid, "w2") is True


async def test_worker_runs_handler_in_job_tenant_context(
    worker_sessionmaker: SM, two_tenants: Worlds
) -> None:
    a, _ = two_tenants
    seen: list[Any] = []

    async def handler(ctx: JobContext) -> None:
        await ctx.progress({"stage": "half"})
        seen.append((ctx.tenant_id, ctx.payload))

    jid = await enqueue(
        worker_sessionmaker, kind="t", payload={"n": 1}, idempotency_key="t1", tenant_id=a.tenant_id
    )
    stop = asyncio.Event()
    w = Worker(
        worker_sessionmaker, {"t": handler}, worker_id="w", concurrency=1, lease_s=30, poll_s=0.05
    )
    task = asyncio.create_task(w.run(stop))
    for _ in range(100):
        if (await status(worker_sessionmaker, jid, a.tenant_id))[0] == "done":
            break
        await asyncio.sleep(0.05)
    stop.set()
    await task
    assert seen == [(a.tenant_id, {"n": 1})]
    assert await status(worker_sessionmaker, jid, a.tenant_id) == ("done", 1)


async def test_handler_exception_marks_retry(worker_sessionmaker: SM) -> None:
    async def boom(ctx: JobContext) -> None:
        raise RuntimeError("nope")

    jid = await enqueue(worker_sessionmaker, kind="b", payload={}, idempotency_key="b1")
    stop = asyncio.Event()
    w = Worker(
        worker_sessionmaker, {"b": boom}, worker_id="w", concurrency=1, lease_s=30, poll_s=0.05
    )
    task = asyncio.create_task(w.run(stop))
    for _ in range(100):
        if (await status(worker_sessionmaker, jid))[1] >= 1 and (
            await status(worker_sessionmaker, jid)
        )[0] == "queued":
            break
        await asyncio.sleep(0.05)
    stop.set()
    await task
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select status, error, run_after > now() as later from jobs where id = :i"),
                {"i": jid},
            )
        ).one()
    assert row.status == "queued" and "nope" in row.error and row.later


async def test_graceful_stop_releases_inflight(worker_sessionmaker: SM) -> None:
    started = asyncio.Event()

    async def block(ctx: JobContext) -> None:
        started.set()
        await asyncio.Event().wait()

    jid = await enqueue(worker_sessionmaker, kind="slow", payload={}, idempotency_key="s1")
    stop = asyncio.Event()
    w = Worker(
        worker_sessionmaker,
        {"slow": block},
        worker_id="w",
        concurrency=1,
        lease_s=30,
        poll_s=0.05,
        grace_s=0.1,
    )
    task = asyncio.create_task(w.run(stop))
    await asyncio.wait_for(started.wait(), 5)
    stop.set()
    await asyncio.wait_for(task, 5)
    assert (await status(worker_sessionmaker, jid))[0] == "queued"


async def test_api_role_cannot_claim_or_complete(app_sessionmaker: SM) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
            await s.execute(text("select * from jobs.claim('x', array['k'], 60)"))


async def test_team_sees_own_and_public_jobs_only(
    worker_sessionmaker: SM, app_sessionmaker: SM, two_tenants: Worlds
) -> None:
    a, b = two_tenants
    pub = await enqueue(worker_sessionmaker, kind="k", payload={}, idempotency_key="pub")
    ja = await enqueue(
        app_sessionmaker, kind="k", payload={}, idempotency_key="a", tenant_id=a.tenant_id
    )
    await enqueue(
        app_sessionmaker, kind="k", payload={}, idempotency_key="b", tenant_id=b.tenant_id
    )
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        seen = set((await s.execute(text("select id from jobs"))).scalars())
    assert seen == {pub, ja}
