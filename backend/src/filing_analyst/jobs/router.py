"""Job status API: a team sees its own jobs plus public (corpus) jobs.

Payloads are never returned."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.principal import Principal, get_principal, principal_session

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])

LIST_JOBS = text(
    "select id, kind, status, attempts, progress, error, created_at, updated_at from jobs "
    "where (cast(:kind as text) is null or kind = :kind) "
    "and (cast(:status as text) is null or status = :status) "
    "order by created_at desc limit :limit"
)
GET_JOB = text(
    "select id, kind, status, attempts, progress, error, created_at, updated_at from jobs "
    "where id = :i"
)


def _job(r: Any) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "kind": r.kind,
        "status": r.status,
        "attempts": r.attempts,
        "progress": r.progress,
        "error": r.error,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


@router.get("")
async def list_jobs(
    request: Request,
    kind: str | None = Query(default=None, max_length=50),
    status: str | None = Query(default=None, pattern="^(queued|running|done|failed)$"),
    limit: int = Query(default=50, ge=1, le=500),
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = (await s.execute(LIST_JOBS, {"kind": kind, "status": status, "limit": limit})).all()
    return [_job(r) for r in rows]


@router.get("/{job_id}")
async def get_job(
    job_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        row = (await s.execute(GET_JOB, {"i": job_id})).first()
    if row is None:
        raise ApiError(404, "not_found", "Job not found.")
    return _job(row)
