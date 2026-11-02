"""Answer feedback (M12 12.7): a vote on each answer, and the team admin's review queue."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.principal import (
    Principal,
    Role,
    get_principal,
    principal_session,
    require_role,
)
from filing_analyst.metrics import ANSWER_FEEDBACK

router = APIRouter(prefix="/api/v1", tags=["feedback"])
Reason = Literal["wrong_number", "wrong_source", "incomplete", "not_relevant", "other"]


class FeedbackIn(BaseModel):
    rating: Literal["up", "down"]
    reason: Reason | None = None
    note: str | None = Field(default=None, max_length=1000)


UPSERT = text(
    "insert into answer_feedback (run_id, tenant_id, user_id, rating, reason, note) "
    "values (:r, :t, :u, :rating, :reason, :note) on conflict (run_id, user_id) do update set "
    "rating = excluded.rating, reason = excluded.reason, note = excluded.note, "
    "created_at = now()"
)


@router.post("/runs/{run_id}/feedback")
async def rate(
    run_id: UUID, body: FeedbackIn, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, str]:
    """One vote per user per answer; a second vote replaces the first. Only your own runs
    (agent_runs is owner-only), so another team's run is simply not found."""
    reason = body.reason if body.rating == "down" else None
    async with principal_session(request, principal) as s:
        found = await s.scalar(text("select 1 from agent_runs where id = :r"), {"r": run_id})
        if found is None:
            raise ApiError(404, "not_found", "run not found")
        await s.execute(
            UPSERT,
            {
                "r": run_id,
                "t": principal.tenant_id,
                "u": principal.user_id,
                "rating": body.rating,
                "reason": reason,
                "note": (body.note or "").strip() or None,
            },
        )
    ANSWER_FEEDBACK.labels(body.rating, reason or "none").inc()
    return {"run_id": str(run_id), "rating": body.rating}


@router.get("/feedback")
async def queue(
    request: Request,
    rating: Literal["up", "down"] | None = Query(default="down"),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_role(Role.ADMIN)),
) -> list[dict[str, Any]]:
    """The team's review queue: rated answers with their question, newest first."""
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text("select * from agent.team_feedback(:rating, :limit)"),
            {"rating": rating, "limit": limit},
        )
        return [
            {
                "run_id": str(r.run_id),
                "question": r.question,
                "answer": r.answer,
                "rating": r.rating,
                "reason": r.reason,
                "note": r.note,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
