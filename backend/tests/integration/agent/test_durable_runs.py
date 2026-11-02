"""Durable run execution (roadmap M11 11.1): runs are leased work, so a run whose process died is
finished by another process, and two resumes never drive one run twice."""

import asyncio
from dataclasses import replace
from typing import Any

from sqlalchemy import text

from filing_analyst.agent.runner import AgentRunner
from filing_analyst.agent.tools.facts import TOOL as FACT_TOOL
from filing_analyst.agent.tools.registry import Registry, Tool, ToolContext, ToolResult
from filing_analyst.db.tenant import tenant_session
from tests.integration.agent.test_runner import ANSWER, CALL, PLAN, Scripted, pool, reply, who  # noqa: F401


def slow_registry(gate: asyncio.Event, calls: dict[str, int]) -> Registry:
    async def slow_fact(ctx: ToolContext, a: Any) -> ToolResult:
        calls["n"] += 1
        if calls["n"] == 1:
            await gate.wait()  # the first driver dies here
        return await FACT_TOOL.run(ctx, a)

    return Registry([Tool("slow_fact", "fact", FACT_TOOL.args_model, False, slow_fact)])


async def started_run(runner: AgentRunner, p: Any, calls: dict[str, int] | None = None) -> Any:
    async for ev in runner.start(p, "What was Apple's revenue in fiscal 2024?"):
        if ev.type == "tool_call":
            while calls is not None and calls["n"] < 1:  # noqa: ASYNC110 - the tool bumps a counter
                await asyncio.sleep(0.01)
            return ev.run_id
    raise AssertionError("no tool call")


async def test_another_runner_finishes_a_run_whose_owner_died(
    agent_deps,
    app_sessionmaker,
    pool,
    two_tenants,  # type: ignore[no-untyped-def]  # noqa: F811
) -> None:
    gate, calls = asyncio.Event(), {"n": 0}
    llm = Scripted(PLAN, CALL, reply("done"), ANSWER)
    deps = replace(agent_deps, llm=llm, registry=slow_registry(gate, calls))
    a_runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-a", lease_s=1.0)
    b_runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-b", lease_s=1.0)
    a, _ = two_tenants
    run_id = await started_run(a_runner, who(a), calls)
    a_runner.kill(run_id)  # process A dies: no release, its heartbeat stops with it
    assert not await b_runner.claim_next()  # A's lease is still valid
    await asyncio.sleep(1.3)
    assert await b_runner.claim_next()  # expired: B claims it and drives it to the end
    assert (await b_runner.status(who(a), run_id)) == "done"
    events = await b_runner.events(who(a), run_id)
    assert events[-1].type == "run_finished" and events[-1].status == "done"  # type: ignore[union-attr]
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert calls["n"] == 2  # the interrupted tool re-ran once, from the checkpoint


async def test_resume_of_a_live_run_attaches(
    agent_deps,
    app_sessionmaker,
    pool,
    two_tenants,  # type: ignore[no-untyped-def]  # noqa: F811
) -> None:
    gate, calls = asyncio.Event(), {"n": 0}
    deps = replace(
        agent_deps,
        llm=Scripted(PLAN, CALL, reply("done"), ANSWER),
        registry=slow_registry(gate, calls),
    )
    a_runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-a", lease_s=30.0)
    b_runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-b", lease_s=30.0)
    a, _ = two_tenants
    first = a_runner.start(who(a), "What was Apple's revenue in fiscal 2024?")
    seen = []
    async for ev in first:
        seen.append(ev)
        if ev.type == "tool_call":
            break
    attached = asyncio.create_task(_collect(b_runner.resume(who(a), seen[0].run_id)))
    await asyncio.sleep(0.5)
    gate.set()  # let A finish
    rest = [ev async for ev in first]
    tail = await asyncio.wait_for(attached, 10)
    assert calls["n"] == 1  # one driver: B attached, it didn't drive
    assert rest[-1].type == "run_finished" and tail[-1].type == "run_finished"
    assert tail[-1].seq == rest[-1].seq


async def _collect(it: Any) -> list[Any]:
    return [ev async for ev in it]


async def test_graceful_drain_requeues(
    agent_deps,
    app_sessionmaker,
    pool,
    two_tenants,  # type: ignore[no-untyped-def]  # noqa: F811
) -> None:
    gate, calls = asyncio.Event(), {"n": 0}
    deps = replace(
        agent_deps,
        llm=Scripted(PLAN, CALL, reply("done"), ANSWER),
        registry=slow_registry(gate, calls),
    )
    runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-a", lease_s=30.0)
    a, _ = two_tenants
    run_id = await started_run(runner, who(a))
    await runner.drain()
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        row = (
            await s.execute(
                text("select status, owner_id from agent_runs where id = :r"), {"r": run_id}
            )
        ).one()
    assert (row.status, row.owner_id) == ("queued", None)


async def test_lost_lease_stops_the_driver(
    agent_deps,
    app_sessionmaker,
    pool,
    two_tenants,
    owner_engine,  # type: ignore[no-untyped-def]  # noqa: F811
) -> None:
    gate, calls = asyncio.Event(), {"n": 0}
    deps = replace(
        agent_deps,
        llm=Scripted(PLAN, CALL, reply("done"), ANSWER),
        registry=slow_registry(gate, calls),
    )
    runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-a", lease_s=0.6)
    a, _ = two_tenants
    run_id = await started_run(runner, who(a))
    async with owner_engine.begin() as c:  # another process took it over (e.g. after a pause)
        await c.execute(
            text("update agent_runs set owner_id = 'proc-z' where id = :r"), {"r": run_id}
        )
    await asyncio.sleep(0.8)  # the next heartbeat finds the lease gone
    assert run_id not in runner._tasks  # the driver stopped instead of racing the new owner


async def test_a_new_run_is_leased_from_its_insert(
    agent_deps,
    app_sessionmaker,
    pool,
    two_tenants,  # type: ignore[no-untyped-def]  # noqa: F811
) -> None:
    """M11 review: a run created 'queued' could be taken by another process's executor between
    its insert and its claim, and then driven twice."""
    gate, calls = asyncio.Event(), {"n": 0}
    deps = replace(
        agent_deps,
        llm=Scripted(PLAN, CALL, reply("done"), ANSWER),
        registry=slow_registry(gate, calls),
    )
    a_runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-a", lease_s=30.0)
    b_runner = AgentRunner(deps, app_sessionmaker, pool, owner_id="proc-b", lease_s=30.0)
    a, _ = two_tenants
    events = a_runner.start(who(a), "What was Apple's revenue in fiscal 2024?")
    first = await anext(events)
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        row = (
            await s.execute(
                text(
                    "select status, owner_id, lease_until > now() as leased from agent_runs "
                    "where id = :r"
                ),
                {"r": first.run_id},
            )
        ).one()
    assert (row.status, row.owner_id, row.leased) == ("running", "proc-a", True)
    assert not await b_runner.claim_next()  # nothing for another executor to take
    gate.set()
    async for _ in events:
        pass


async def test_a_release_never_reopens_a_finished_run(
    agent_deps,
    app_sessionmaker,
    pool,
    two_tenants,  # type: ignore[no-untyped-def]  # noqa: F811
) -> None:
    """M11 review: a drain racing a run's finish handed the 'done' run back as 'queued'."""
    a, _ = two_tenants
    gate = asyncio.Event()
    gate.set()
    registry = slow_registry(gate, {"n": 0})
    runner = AgentRunner(
        replace(agent_deps, llm=Scripted(PLAN, CALL, reply("done"), ANSWER), registry=registry),
        app_sessionmaker,
        pool,
        owner_id="proc-a",
    )
    async for ev in runner.start(who(a), "What was Apple's revenue in fiscal 2024?"):
        run_id = ev.run_id
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        await s.execute(  # as if the drain's release ran just after the finish
            text("update agent_runs set owner_id = 'proc-a' where id = :r"), {"r": run_id}
        )
    await runner._release_lease(run_id, "queued")
    assert (await runner.status(who(a), run_id)) == "done"
