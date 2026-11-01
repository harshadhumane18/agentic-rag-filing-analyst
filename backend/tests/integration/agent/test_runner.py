import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.runner import AgentRunner, reset_connection
from filing_analyst.agent.tools.facts import TOOL as FACT_TOOL
from filing_analyst.agent.tools.registry import Registry, Tool, ToolContext, ToolResult
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.types import ChatResponse, ToolCall
from tests.conftest import DbUrls
from tests.factories import TenantWorld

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


PLAN = reply(json.dumps({"steps": ["look up revenue"], "companies": ["Apple"]}))
CALL = reply(
    calls=[
        ToolCall(
            id="c1",
            name="slow_fact",
            arguments={"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024},
        )
    ]
)
ANSWER = reply(
    json.dumps(
        {
            "answer": "x",
            "abstain": False,
            "claims": [
                {
                    "text": "Apple's FY2024 revenue was $391.0 billion.",
                    "kind": "numeric",
                    "citations": ["E1"],
                }
            ],
        }
    )
)


class Scripted:
    def __init__(self, *responses: ChatResponse) -> None:
        self.responses = list(responses)

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        return self.responses.pop(0)


@pytest.fixture
async def pool(migrated_db: DbUrls) -> AsyncIterator[AsyncConnectionPool]:
    url = migrated_db.app.replace("postgresql+psycopg://", "postgresql://")
    p = AsyncConnectionPool(
        url,
        kwargs={"autocommit": True, "row_factory": dict_row},
        reset=reset_connection,
        open=False,
    )
    await p.open()
    yield p
    await p.close()


def who(w: TenantWorld) -> Principal:
    return Principal(w.admin_id, w.tenant_id, Role.ADMIN, "session")


async def test_kill_during_tool_resumes_from_checkpoint(
    agent_deps: AgentDeps,
    app_sessionmaker: SM,
    pool: AsyncConnectionPool,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    gate, calls = asyncio.Event(), {"n": 0}

    async def slow_fact(ctx: ToolContext, a: Any) -> ToolResult:
        calls["n"] += 1
        if calls["n"] == 1:
            await gate.wait()  # the "process" dies here
        return await FACT_TOOL.run(ctx, a)

    reg = Registry([Tool("slow_fact", "fact", FACT_TOOL.args_model, False, slow_fact)])
    deps = replace(agent_deps, llm=Scripted(PLAN, CALL, reply("done"), ANSWER), registry=reg)  # type: ignore[arg-type]
    runner = AgentRunner(deps, app_sessionmaker, pool)
    a, _ = two_tenants
    seen = []
    async for ev in runner.start(who(a), "What was Apple's revenue in fiscal 2024?"):
        seen.append(ev)
        if ev.type == "tool_call":
            run_id = ev.run_id
            while calls["n"] < 1:  # the tool has started (tools in a round run concurrently)
                await asyncio.sleep(0.01)  # noqa: ASYNC110 - polls a counter the tool bumps
            runner.kill(run_id)  # simulate the API process dying mid-tool
            break
    assert (await runner.status(who(a), run_id)) == "running"
    resumed = [ev async for ev in runner.resume(who(a), run_id)]
    assert resumed[-1].type == "run_finished" and resumed[-1].status == "done"  # type: ignore[union-attr]
    answer = next(ev for ev in resumed if ev.type == "answer")
    assert answer.answer.claims[0].verified  # type: ignore[union-attr]
    assert calls["n"] == 2  # the interrupted tool re-ran from the last checkpoint
    events = await runner.events(who(a), run_id)
    assert [e.seq for e in events] == list(range(1, len(events) + 1))  # contiguous across the kill
    assert (await runner.status(who(a), run_id)) == "done"


async def test_events_are_persisted_and_private_to_the_user(
    agent_deps: AgentDeps,
    app_sessionmaker: SM,
    pool: AsyncConnectionPool,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    deps = replace(
        agent_deps,
        llm=Scripted(reply(json.dumps({"steps": [], "companies": []})), reply("nothing")),
    )  # type: ignore[arg-type]
    runner = AgentRunner(deps, app_sessionmaker, pool)
    a, b = two_tenants
    streamed = [ev async for ev in runner.start(who(a), "What did Apple say about zebras?")]
    assert streamed[0].type == "run_started" and streamed[-1].type == "run_finished"
    rid = streamed[0].run_id
    assert [e.seq for e in await runner.events(who(a), rid)] == [e.seq for e in streamed]
    assert await runner.events(who(b), rid) == []  # another team sees nothing
    with pytest.raises(LookupError):
        _ = [ev async for ev in runner.resume(who(b), rid)]


async def test_sweep_marks_stale_runs_interrupted(
    agent_deps: AgentDeps,
    app_sessionmaker: SM,
    pool: AsyncConnectionPool,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    a, _ = two_tenants
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        await s.execute(
            text(
                "insert into agent_runs (tenant_id, user_id, question, status, created_at) values (:t, :u, 'q', 'running', now() - interval '1 hour')"
            ),
            {"t": a.tenant_id, "u": a.admin_id},
        )
    runner = AgentRunner(agent_deps, app_sessionmaker, pool)
    assert await runner.sweep() == 1


async def test_a_recorded_run_replays_deterministically(
    agent_deps: AgentDeps,
    app_sessionmaker: SM,
    pool: AsyncConnectionPool,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    from filing_analyst.agent.replay import replay_run

    reg = Registry([Tool("slow_fact", "fact", FACT_TOOL.args_model, False, FACT_TOOL.run)])
    deps = replace(agent_deps, llm=Scripted(PLAN, CALL, reply("done"), ANSWER), registry=reg)  # type: ignore[arg-type]
    a, _ = two_tenants
    streamed = [
        ev
        async for ev in AgentRunner(deps, app_sessionmaker, pool).start(
            who(a), "What was Apple's revenue in fiscal 2024?"
        )
    ]
    rid = streamed[0].run_id
    stored, replayed = await replay_run(
        replace(deps, llm=Scripted()), app_sessionmaker, who(a), rid
    )  # type: ignore[arg-type]
    assert replayed == stored and not stored["abstained"]  # no live LLM call was needed


async def test_client_disconnect_does_not_lose_run(
    agent_deps: AgentDeps,
    app_sessionmaker: SM,
    pool: AsyncConnectionPool,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    reg = Registry([Tool("slow_fact", "fact", FACT_TOOL.args_model, False, FACT_TOOL.run)])
    deps = replace(agent_deps, llm=Scripted(PLAN, CALL, reply("done"), ANSWER), registry=reg)  # type: ignore[arg-type]
    runner = AgentRunner(deps, app_sessionmaker, pool)
    a, _ = two_tenants
    stream = runner.start(who(a), "What was Apple's revenue in fiscal 2024?")
    first = await anext(stream)
    await stream.aclose()  # the client went away after the first event
    for _ in range(100):
        if await runner.status(who(a), first.run_id) != "running":
            break
        await asyncio.sleep(0.05)
    assert await runner.status(who(a), first.run_id) == "done"
    assert [e.type for e in await runner.events(who(a), first.run_id)][-2:] == [
        "answer",
        "run_finished",
    ]
