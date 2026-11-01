"""Job queue client. All state transitions go through the jobs.* SECURITY DEFINER functions."""

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session

SM = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class Job:
    id: UUID
    kind: str
    payload: dict[str, Any]
    tenant_id: UUID | None
    requested_by: UUID | None
    attempts: int
    max_attempts: int


async def enqueue(
    sm: SM,
    *,
    kind: str,
    payload: dict[str, Any],
    idempotency_key: str,
    tenant_id: UUID | None = None,
    requested_by: UUID | None = None,
    max_attempts: int = 5,
) -> UUID:
    """Insert once per idempotency key (returns the existing job's id on repeat)."""
    async with tenant_session(sm, tenant_id=tenant_id, user_id=requested_by) as s:
        new = (
            await s.execute(
                text(
                    "insert into jobs (kind, payload, idempotency_key, tenant_id, requested_by, "
                    "max_attempts) "
                    "values (:k, cast(:p as jsonb), :key, :t, :u, :m) "
                    "on conflict (idempotency_key) do nothing returning id"
                ),
                {
                    "k": kind,
                    "p": json.dumps(payload),
                    "key": idempotency_key,
                    "t": tenant_id,
                    "u": requested_by,
                    "m": max_attempts,
                },
            )
        ).scalar()
        if new is None:
            new = (
                await s.execute(
                    text("select id from jobs where idempotency_key = :key"),
                    {"key": idempotency_key},
                )
            ).scalar()
    if new is None:
        raise RuntimeError(f"idempotency key {idempotency_key!r} is used outside this scope")
    return UUID(str(new))


class JobQueue:
    def __init__(self, sm: SM) -> None:
        self._sm = sm

    async def _call(self, sql: str, **params: Any) -> Any:
        async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
            return (await s.execute(text(sql), params)).first()

    async def claim(self, worker: str, kinds: list[str], lease_s: int) -> Job | None:
        row = await self._call("select * from jobs.claim(:w, :k, :l)", w=worker, k=kinds, l=lease_s)
        if row is None:
            return None
        return Job(
            id=UUID(str(row.id)),
            kind=row.kind,
            payload=dict(row.payload),
            tenant_id=UUID(str(row.tenant_id)) if row.tenant_id else None,
            requested_by=UUID(str(row.requested_by)) if row.requested_by else None,
            attempts=row.attempts,
            max_attempts=row.max_attempts,
        )

    async def heartbeat(
        self, job_id: UUID, worker: str, lease_s: int, progress: dict[str, Any] | None = None
    ) -> bool:
        row = await self._call(
            "select jobs.heartbeat(:i, :w, :l, cast(:p as jsonb)) as ok",
            i=job_id,
            w=worker,
            l=lease_s,
            p=json.dumps(progress) if progress else None,
        )
        return bool(row.ok)

    async def complete(self, job_id: UUID, worker: str) -> bool:
        return bool((await self._call("select jobs.complete(:i, :w) as ok", i=job_id, w=worker)).ok)

    async def fail(self, job_id: UUID, worker: str, error: str, retry_in_s: int) -> str | None:
        row = await self._call(
            "select jobs.fail(:i, :w, :e, :r) as s", i=job_id, w=worker, e=error, r=retry_in_s
        )
        return row.s if row else None

    async def release(self, job_id: UUID, worker: str) -> bool:
        return bool((await self._call("select jobs.release(:i, :w) as ok", i=job_id, w=worker)).ok)

    async def requeue_failed(self, kinds: list[str]) -> int:
        return int((await self._call("select jobs.requeue_failed(:k) as n", k=kinds)).n)

    async def reap(self) -> int:
        return int((await self._call("select jobs.reap() as n")).n)

    async def purge_sessions(self, idle_s: int) -> int:
        """Expired and idle sign-in sessions (M10); run from the reaper loop with the API's idle
        window (settings.session_idle_s), so a longer window isn't cut short here."""
        return int((await self._call("select auth.purge_sessions(:i) as n", i=idle_s)).n)
