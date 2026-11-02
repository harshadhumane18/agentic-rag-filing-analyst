"""Worker runtime: claim → run handler (with lease heartbeats) → complete / fail with backoff.

Graceful shutdown: on stop, no new claims; in-flight jobs get `grace_s` to finish, then they are
cancelled and released back to the queue. `python -m filing_analyst.jobs.worker` runs it.
"""

import asyncio
import contextlib
import logging
import os
import signal
import socket
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.jobs.queue import Job, JobQueue

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobContext:
    job_id: UUID
    kind: str
    payload: dict[str, Any]
    tenant_id: UUID | None
    requested_by: UUID | None
    attempt: int
    progress: Callable[[dict[str, Any]], Awaitable[None]] = field(repr=False)
    max_attempts: int = 5

    @property
    def final_attempt(self) -> bool:
        return self.attempt >= self.max_attempts


Handler = Callable[[JobContext], Coroutine[Any, Any, None]]


class Worker:
    def __init__(
        self,
        sm: async_sessionmaker[AsyncSession],
        handlers: dict[str, Handler],
        *,
        worker_id: str,
        concurrency: int,
        lease_s: int,
        poll_s: float = 1.0,
        grace_s: float = 30.0,
        reap_every_s: float = 60.0,
        retry_base_s: int = 30,
        retry_cap_s: int = 600,
        error_backoff_s: float = 5.0,
        session_idle_s: int = 4 * 3600,
    ) -> None:
        self._q = JobQueue(sm)
        self._handlers = handlers
        self._id, self._n, self._lease = worker_id, concurrency, lease_s
        self._poll, self._grace, self._reap_every = poll_s, grace_s, reap_every_s
        self._retry_base, self._retry_cap = retry_base_s, retry_cap_s
        self._inflight: dict[UUID, asyncio.Task[None]] = {}
        self._error_backoff = error_backoff_s
        self._session_idle_s = session_idle_s

    async def run(self, stop: asyncio.Event) -> None:
        slots = [asyncio.create_task(self._slot(stop, i)) for i in range(self._n)]
        reaper = asyncio.create_task(self._reaper(stop))
        await stop.wait()
        if self._inflight:
            _, pending = await asyncio.wait(list(self._inflight.values()), timeout=self._grace)
            for t in pending:
                t.cancel()
        await asyncio.gather(*slots, reaper, return_exceptions=True)

    async def _reaper(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            with contextlib.suppress(Exception):
                if n := await self._q.reap():
                    log.warning("re-queued %d jobs with expired leases", n)
            with contextlib.suppress(Exception):
                await self._q.purge_sessions(self._session_idle_s)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._reap_every)

    async def _slot(self, stop: asyncio.Event, i: int) -> None:
        worker = f"{self._id}/{i}"
        while not stop.is_set():
            try:
                job = await self._q.claim(worker, list(self._handlers), self._lease)
            except Exception:  # DB blip: keep the slot alive instead of dying silently
                log.warning("claim failed; retrying in %.1fs", self._error_backoff, exc_info=True)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), self._error_backoff)
                continue
            if job is None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), self._poll)
                continue
            task = asyncio.create_task(self._run_job(job, worker))
            self._inflight[job.id] = task
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                pass
            finally:
                self._inflight.pop(job.id, None)
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _run_job(self, job: Job, worker: str) -> None:
        async def progress(p: dict[str, Any]) -> None:
            await self._q.heartbeat(job.id, worker, self._lease, p)

        ctx = JobContext(
            job.id,
            job.kind,
            job.payload,
            job.tenant_id,
            job.requested_by,
            job.attempts,
            progress,
            job.max_attempts,
        )
        handler = asyncio.create_task(self._handlers[job.kind](ctx))
        beat = asyncio.create_task(self._heartbeat(job, worker, handler))
        try:
            await handler
        except asyncio.CancelledError:
            await self._q.release(job.id, worker)  # shutdown or lost lease: back to the queue
            log.info("released job %s (%s)", job.id, job.kind)
            raise
        except Exception as exc:
            retry = min(self._retry_cap, self._retry_base * 2 ** (job.attempts - 1))
            status = await self._q.fail(job.id, worker, f"{type(exc).__name__}: {exc}", retry)
            log.warning(
                "job %s (%s) failed attempt %d → %s",
                job.id,
                job.kind,
                job.attempts,
                status,
                exc_info=True,
            )
        else:
            await self._q.complete(job.id, worker)
        finally:
            beat.cancel()

    async def _heartbeat(self, job: Job, worker: str, handler: asyncio.Task[None]) -> None:
        while True:
            await asyncio.sleep(max(1.0, self._lease / 3))
            try:
                alive = await self._q.heartbeat(job.id, worker, self._lease)
            except Exception:  # transient error: keep beating; the lease outlives one miss
                log.warning("heartbeat failed for job %s", job.id, exc_info=True)
                continue
            if not alive:
                log.warning("lost lease on job %s; cancelling", job.id)
                handler.cancel()
                return


def main() -> None:  # pragma: no cover - process entry point
    from filing_analyst.config import get_settings
    from filing_analyst.db.engine import make_engine, make_sessionmaker
    from filing_analyst.jobs.registry import build_handlers
    from filing_analyst.logging import configure_logging

    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.db_worker_url is None:
        raise SystemExit("FA_DB_WORKER_URL is required for the worker")

    async def amain() -> None:
        engine = make_engine(
            settings.db_worker_url.get_secret_value(),  # type: ignore[union-attr]
            application_name="fa-worker",
        )
        sm = make_sessionmaker(engine)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        handlers = await build_handlers(settings, sm)
        worker = Worker(
            sm,
            handlers,
            worker_id=f"{socket.gethostname()}-{os.getpid()}",
            concurrency=settings.worker_concurrency,
            lease_s=settings.job_lease_s,
            grace_s=float(os.environ.get("FA_WORKER_GRACE_S", "30")),
            session_idle_s=settings.session_idle_s,
        )
        log.info("worker started: kinds=%s", sorted(handlers))
        await worker.run(stop)
        await engine.dispose()

    asyncio.run(amain())


if __name__ == "__main__":
    main()
