"""In-app notifications, derived from approvals and jobs (no table to keep in sync).

- approval_requested: pending approvals in my team (admins act on these)
- approval_decided: decisions on approvals I requested
- ingestion_finished: the ingestion job behind an approval I requested finished or failed
"""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from filing_analyst.auth.principal import Principal, Role, get_principal, principal_session

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

PENDING = text(
    "select id, args->>'ticker' as ticker, created_at as at from approvals "
    "where status = 'pending' and created_at > :since order by created_at desc limit 50"
)
DECIDED = text(
    "select id, args->>'ticker' as ticker, status, decided_at as at from approvals "
    "where requested_by = :u and status <> 'pending' and decided_at > :since "
    "order by decided_at desc limit 50"
)
FINISHED = text(
    "select a.id, a.args->>'ticker' as ticker, j.status, j.updated_at as at from approvals a "
    "join jobs j on j.id = a.job_id where a.requested_by = :u "
    "and j.status in ('done', 'failed') and j.updated_at > :since "
    "order by j.updated_at desc limit 50"
)


@router.get("")
async def list_notifications(
    request: Request,
    since: datetime = Query(default=EPOCH),
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    params = {"u": principal.user_id, "since": since}
    async with principal_session(request, principal) as s:
        if principal.role is Role.ADMIN:
            for r in await s.execute(PENDING, params):
                out.append(
                    {
                        "id": f"req-{r.id}",
                        "kind": "approval_requested",
                        "text": f"Approval requested: add {r.ticker} to the corpus",
                        "at": r.at.isoformat(),
                        "link": "/notes#approvals",
                    }
                )
        for r in await s.execute(DECIDED, params):
            out.append(
                {
                    "id": f"dec-{r.id}",
                    "kind": "approval_decided",
                    "text": f"Your request to add {r.ticker} was {r.status}",
                    "at": r.at.isoformat(),
                    "link": "/chat",
                }
            )
        for r in await s.execute(FINISHED, params):
            verb = "is ready to ask about" if r.status == "done" else "failed to ingest"
            out.append(
                {
                    "id": f"job-{r.id}",
                    "kind": "ingestion_finished",
                    "text": f"{r.ticker} {verb}",
                    "at": r.at.isoformat(),
                    "link": "/chat",
                }
            )
    return sorted(out, key=lambda n: str(n["at"]), reverse=True)
