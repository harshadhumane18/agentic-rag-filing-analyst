import asyncio
import json
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from filing_analyst.agent.approvals import decide
from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.graph import build_graph, run_config
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.types import ChatResponse, ToolCall
from tests.factories import TenantWorld, add_member, make_user

SM = async_sessionmaker[AsyncSession]


def reply(content: str | None = None, calls: list[ToolCall] | None = None) -> ChatResponse:
    return ChatResponse(
        content=content,
        tool_calls=calls or [],
        finish_reason="stop",
        usage=None,
        provider="f",
        model="m",
        latency_ms=1,
    )


def script() -> list[ChatResponse]:
    plan = reply(json.dumps({"steps": ["check coverage"], "companies": ["Ford"]}))
    return [
        plan,
        reply(calls=[ToolCall(id="c1", name="ingest_company", arguments={"ticker": "F"})]),
    ]


class Scripted:
    def __init__(self, responses: list[ChatResponse]) -> None:
        self.responses = responses

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        return self.responses.pop(0)


async def new_run(sm: SM, p: Principal) -> str:
    async with tenant_session(sm, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        rid = (
            await s.execute(
                text(
                    "insert into agent_runs (tenant_id, user_id, question, status) values (:t, :u, 'q', 'running') returning id"
                ),
                {"t": p.tenant_id, "u": p.user_id},
            )
        ).scalar_one()
    return str(rid)


async def ask(
    deps: AgentDeps, sm: SM, p: Principal, eval_mode: bool = False
) -> tuple[Any, list[tuple[str, dict[str, Any]]], Any, Any]:
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, **payload: Any) -> None:
        events.append((kind, payload))

    graph = build_graph(replace(deps, llm=Scripted(script())), InMemorySaver())  # type: ignore[arg-type]
    cfg = run_config(await new_run(sm, p), emit, p, eval_mode)
    out = await graph.ainvoke({"question": "What was Ford's revenue?", "history": []}, cfg)
    return out, events, graph, cfg


def principal(w: TenantWorld, role: Role = Role.ADMIN, user: UUID | None = None) -> Principal:
    return Principal(user or w.admin_id, w.tenant_id, role, "session")


async def jobs(sm: SM) -> list[Any]:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        return list(
            (
                await s.execute(
                    text(
                        "select id, idempotency_key, tenant_id from jobs where kind = 'ingest_company'"
                    )
                )
            ).all()
        )


async def test_admin_inline_approval_resumes_and_enqueues_one_public_job(
    agent_deps: AgentDeps, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, _ = two_tenants
    admin = principal(a)
    out, events, graph, cfg = await ask(agent_deps, app_sessionmaker, admin)
    assert "__interrupt__" in out
    (req,) = [p for k, p in events if k == "approval_required"]
    assert req["inline"] and req["tool"] == "ingest_company" and req["args"] == {"ticker": "F"}
    decided = await decide(agent_deps, admin, req["approval_id"], approve=True)
    assert decided.status == "approved" and decided.job_id is not None
    final = await graph.ainvoke(
        Command(resume={"approved": True, "job_id": str(decided.job_id)}), cfg
    )
    assert final["answer"]["abstain_reason"] == "ingestion_started"
    (job,) = await jobs(app_sessionmaker)
    assert job.idempotency_key == "company:0000037996:3" and job.tenant_id is None


async def test_admin_reject_ends_cleanly(
    agent_deps: AgentDeps, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, _ = two_tenants
    out, events, graph, cfg = await ask(agent_deps, app_sessionmaker, principal(a))
    (req,) = [p for k, p in events if k == "approval_required"]
    await decide(agent_deps, principal(a), req["approval_id"], approve=False)
    final = await graph.ainvoke(Command(resume={"approved": False}), cfg)
    assert (
        final["answer"]["abstain_reason"] == "ingestion_not_approved"
        and await jobs(app_sessionmaker) == []
    )


async def test_analyst_request_goes_to_team_queue_and_analyst_cannot_decide(
    agent_deps: AgentDeps,
    app_sessionmaker: SM,
    owner_engine: AsyncEngine,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    a, _ = two_tenants
    uid = await make_user(owner_engine, "analyst@alpha.test")
    await add_member(owner_engine, uid, a.tenant_id, "analyst")
    analyst = principal(a, Role.ANALYST, uid)
    out, events, _, _ = await ask(agent_deps, app_sessionmaker, analyst)
    assert "__interrupt__" not in out and out["answer"]["abstain_reason"] == "approval_requested"
    (req,) = [p for k, p in events if k == "approval_required"]
    assert req["inline"] is False
    with pytest.raises(PermissionError):
        await decide(agent_deps, analyst, req["approval_id"], approve=True)
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        row = (await s.execute(text("select status, requested_by from approvals"))).one()
    assert (row.status, row.requested_by) == ("pending", uid)  # the team admin sees it


async def test_two_teams_requesting_the_same_company_share_one_job(
    agent_deps: AgentDeps, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    ids = []
    for w in two_tenants:
        _, events, _, _ = await ask(agent_deps, app_sessionmaker, principal(w))
        (req,) = [p for k, p in events if k == "approval_required"]
        ids.append(
            (await decide(agent_deps, principal(w), req["approval_id"], approve=True)).job_id
        )
    assert ids[0] == ids[1] and len(await jobs(app_sessionmaker)) == 1


async def test_eval_mode_auto_rejects_without_an_approval_record(
    agent_deps: AgentDeps, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, _ = two_tenants
    out, events, _, _ = await ask(agent_deps, app_sessionmaker, principal(a), eval_mode=True)
    assert out["answer"]["abstained"] and "ingestion proposed" in out["answer"]["abstain_reason"]
    assert not [k for k, _ in events if k == "approval_required"]
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        assert (await s.execute(text("select count(*) from approvals"))).scalar_one() == 0


_ = uuid4


async def test_two_admins_deciding_at_once_one_wins(
    agent_deps: AgentDeps, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    """No row lock is held across the enqueue (M11 review): the conditional update decides."""
    a, _ = two_tenants
    _, events, _, _ = await ask(agent_deps, app_sessionmaker, principal(a))
    (req,) = [p for k, p in events if k == "approval_required"]
    got = await asyncio.gather(
        decide(agent_deps, principal(a), req["approval_id"], approve=True),
        decide(agent_deps, principal(a), req["approval_id"], approve=False),
        return_exceptions=True,
    )
    assert sorted(type(g).__name__ for g in got) == ["Decision", "LookupError"]
