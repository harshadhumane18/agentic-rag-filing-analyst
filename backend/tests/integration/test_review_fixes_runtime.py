"""M1 review fixes: worker resilience (#6), note file cleanup (#8), strategy sets (#10), requeue (#11)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.embed import get_embedder
from filing_analyst.jobs.queue import JobQueue, enqueue
from filing_analyst.jobs.worker import JobContext, Worker
from filing_analyst.notes.pipeline import ingest_note, note_path
from tests.embedders import HashEmbedder
from tests.helpers import test_settings
from tests.integration.test_ingest_pipeline import (
    AAPL_10K,
    ctx,
    filing_payload,
    mock_document,
    q,
)  # noqa: F401
from tests.integration.test_notes import note_env, run_pending_note_jobs, tenant_of, upload  # noqa: F401

SM = async_sessionmaker[AsyncSession]


async def test_worker_survives_a_claim_error(
    worker_sessionmaker: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, calls = JobQueue.claim, {"n": 0}

    async def flaky(self, *a: Any, **k: Any):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("db restarting")
        return await real(self, *a, **k)

    monkeypatch.setattr(JobQueue, "claim", flaky)
    done = asyncio.Event()

    async def handler(c: JobContext) -> None:
        done.set()

    await enqueue(worker_sessionmaker, kind="r", payload={}, idempotency_key="resilient")
    stop = asyncio.Event()
    w = Worker(
        worker_sessionmaker,
        {"r": handler},
        worker_id="w",
        concurrency=1,
        lease_s=30,
        poll_s=0.05,
        error_backoff_s=0.05,
    )
    task = asyncio.create_task(w.run(stop))
    await asyncio.wait_for(done.wait(), 10)
    stop.set()
    await task


async def test_requeue_failed_jobs(worker_sessionmaker: SM) -> None:
    jid = await enqueue(
        worker_sessionmaker, kind="k", payload={}, idempotency_key="rq", max_attempts=1
    )
    qq = JobQueue(worker_sessionmaker)
    job = await qq.claim("w", ["k"], 60)
    assert job and await qq.fail(job.id, "w", "boom", 0) == "failed"
    assert await qq.requeue_failed(["k"]) == 1
    again = await qq.claim("w", ["k"], 60)
    assert again is not None and again.id == jid and again.attempts == 1


@respx.mock
async def test_document_records_strategies_and_superset_reingests(
    worker_sessionmaker: SM, deps: Any
) -> None:
    from filing_analyst.ingest.pipeline import Deps, ingest_filing

    mock_document(AAPL_10K)
    only = Deps(
        deps.sm,
        deps.edgar,
        deps.embedder,
        deps.corpus,
        deps.concepts,
        strategies=("section_tables",),
    )
    await ingest_filing(only, ctx("ingest_filing", filing_payload(AAPL_10K)))
    (row,) = await q(worker_sessionmaker, "select strategies from documents")
    assert row.strategies == ["section_tables"]
    await ingest_filing(
        deps,
        ctx(
            "ingest_filing",
            filing_payload(AAPL_10K) | {"strategies": ["fixed", "section", "section_tables"]},
        ),
    )
    (row,) = await q(worker_sessionmaker, "select strategies from documents")
    assert sorted(row.strategies) == ["fixed", "section", "section_tables"]
    assert {
        r.strategy for r in await q(worker_sessionmaker, "select distinct strategy from chunks")
    } == {"fixed", "section", "section_tables"}


def test_embedding_threads_reach_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    import filing_analyst.ingest.embed as embed

    seen: dict[str, Any] = {}
    monkeypatch.setattr(embed, "FastEmbedder", lambda *a, **k: seen.update(k) or HashEmbedder())
    get_embedder(test_settings(embedding_threads=6))
    assert seen["threads"] == 6


async def test_note_delete_removes_upload_and_missing_note_job_is_clean(
    note_env: dict[str, Any],
) -> None:  # noqa: F811
    a, deps = note_env["a"], note_env["deps"]
    note_id = (await upload(a)).json()["id"]
    ta = await tenant_of(a)
    path = note_path(deps.data_dir, ta, UUID(note_id))
    assert path.exists()
    assert (await a.delete(f"/api/v1/notes/{note_id}")).status_code == 204
    assert not path.exists()

    async def progress(p: dict[str, Any]) -> None:
        return None

    # the queued job for the deleted note completes cleanly (no retry storm)
    await ingest_note(
        deps, JobContext(uuid4(), "ingest_note", {"note_id": note_id}, ta, None, 1, progress)
    )


async def test_final_failure_removes_upload(
    note_env: dict[str, Any],
    worker_sessionmaker: SM,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import filing_analyst.notes.pipeline as np

    a, deps = note_env["a"], note_env["deps"]
    note_id = UUID((await upload(a)).json()["id"])
    ta = await tenant_of(a)

    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("embedder down")

    monkeypatch.setattr(deps.embedder, "embed_documents", boom)

    async def progress(p: dict[str, Any]) -> None:
        return None

    with pytest.raises(RuntimeError):
        await np.ingest_note(
            deps,
            JobContext(
                uuid4(),
                "ingest_note",
                {"note_id": str(note_id)},
                ta,
                None,
                5,
                progress,
                max_attempts=5,
            ),
        )
    assert not note_path(deps.data_dir, ta, note_id).exists()


async def test_corrupt_pdf_is_422(note_env: dict[str, Any]) -> None:  # noqa: F811
    r = await upload(note_env["a"], b"%PDF-1.4 garbage", name="x.pdf", mime="application/pdf")
    assert r.status_code == 422 and r.json()["error"]["code"] == "unreadable_pdf"


async def test_note_document_unique_index_exists(owner_engine) -> None:  # type: ignore[no-untyped-def]
    async with owner_engine.connect() as c:
        idx = (
            (
                await c.execute(
                    text(
                        "select indexdef from pg_indexes where tablename='documents' "
                        "and indexdef like '%note_id%'"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert any("UNIQUE" in i for i in idx)


async def test_api_cannot_set_job_status_on_insert(app_sessionmaker: SM, two_tenants) -> None:  # type: ignore[no-untyped-def]
    a, _ = two_tenants
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
            await s.execute(
                text(
                    "insert into jobs (kind, idempotency_key, tenant_id, status) "
                    "values ('x', 'forged', :t, 'done')"
                ),
                {"t": a.tenant_id},
            )
