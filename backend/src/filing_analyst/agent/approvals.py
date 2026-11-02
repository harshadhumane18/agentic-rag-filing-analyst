"""Human approval for side-effect tools (spec 8.2): audited, team-visible, de-duplicated.

Two graph nodes, because a LangGraph interrupt re-runs its node on resume:
`request_approval` records the request once (and ends the run for analysts or in eval mode);
`await_approval` only pauses for an admin's inline decision.
"""

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from sqlalchemy import text

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.nodes import _emit, _principal
from filing_analyst.agent.state import AgentState
from filing_analyst.agent.tools.ingest import enqueue_ingest
from filing_analyst.agent.tools.registry import ToolContext
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session

INSERT = text(
    "insert into approvals (tenant_id, run_id, requested_by, tool, args, status) "
    "values (:t, :r, :u, :tool, cast(:a as jsonb), 'pending') returning id"
)
PENDING = text("select id, tool, args from approvals where id = :i and status = 'pending'")
DECIDE = text(
    "update approvals set status = :s, decided_by = :u, decided_at = now(), job_id = :j "
    "where id = :i and status = 'pending' returning id"
)


@dataclass(frozen=True)
class Decision:
    approval_id: UUID
    status: str
    job_id: UUID | None


async def decide(
    deps: AgentDeps, principal: Principal, approval_id: UUID | str, approve: bool
) -> Decision:
    """No transaction stays open while the job is enqueued (that may download EDGAR's ticker
    list): read, enqueue (idempotent per company), then a conditional update, so of two admins
    deciding at once exactly one wins and the other gets LookupError (409)."""
    if principal.role is not Role.ADMIN:
        raise PermissionError("only a team admin can decide approvals")

    def session() -> Any:
        return tenant_session(deps.sm_app, tenant_id=principal.tenant_id, user_id=principal.user_id)

    async with session() as s:
        row = (await s.execute(PENDING, {"i": approval_id})).first()
    if row is None:
        raise LookupError("no pending approval with that id in this team")
    job = None
    if approve and row.tool == "ingest_company":
        ctx = ToolContext(principal, {}, deps)
        job, _ = await enqueue_ingest(ctx, str(row.args["ticker"]))
    status = "approved" if approve else "rejected"
    async with session() as s:
        won = await s.scalar(
            DECIDE, {"s": status, "u": principal.user_id, "j": job, "i": approval_id}
        )
    if won is None:
        raise LookupError("no pending approval with that id in this team")
    return Decision(UUID(str(approval_id)), status, job)


def make_approval_nodes(deps: AgentDeps) -> dict[str, Any]:
    async def request_approval(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        pending = state.get("pending") or {}
        if config.get("configurable", {}).get("eval_mode"):
            return {"abstain_reason": "company not covered; ingestion proposed"}
        principal = _principal(config)
        if principal is None:
            return {"abstain_reason": "this action needs a team member's approval"}
        run_id = config["configurable"]["thread_id"]
        async with tenant_session(
            deps.sm_app, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as s:
            approval = (
                await s.execute(
                    INSERT,
                    {
                        "t": principal.tenant_id,
                        "r": run_id,
                        "u": principal.user_id,
                        "tool": pending["name"],
                        "a": json.dumps(pending["arguments"]),
                    },
                )
            ).scalar_one()
        inline = principal.role is Role.ADMIN
        await _emit(
            config,
            "approval_required",
            approval_id=str(approval),
            tool=pending["name"],
            args=pending["arguments"],
            inline=inline,
        )
        if not inline:
            return {"abstain_reason": "approval_requested"}
        return {"approval_id": str(approval)}

    async def await_approval(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        decision = interrupt(
            {
                "approval_id": state.get("approval_id"),
                "tool": (state.get("pending") or {}).get("name"),
            }
        )
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else False
        return {"abstain_reason": "ingestion_started" if approved else "ingestion_not_approved"}

    return {"request_approval": request_approval, "await_approval": await_approval}
