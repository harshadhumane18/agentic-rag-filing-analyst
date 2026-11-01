"""Capacity control (roadmap M11 11.2): over the concurrent-run caps, /ask refuses politely with
Retry-After instead of queueing callers into 30-second pool timeouts."""

import asyncio
from dataclasses import replace
from typing import Any

from sqlalchemy import text

from tests.integration.agent.test_api import Scripted, ask, clients  # noqa: F401 - fixture


async def busy_run(owner: Any, team: str) -> Any:
    async with owner.begin() as c:
        return (
            await c.execute(
                text(
                    "insert into agent_runs (tenant_id, user_id, question, status, owner_id, "
                    "lease_until) select t.id, m.user_id, 'q', 'running', 'elsewhere', "
                    "now() + interval '1 minute' from tenants t join memberships m "
                    "on m.tenant_id = t.id where t.slug = :s limit 1 returning id"
                ),
                {"s": team},
            )
        ).scalar_one()


async def test_team_cap_refuses_with_retry_after(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"max_concurrent_runs_per_team": 1})
    run = await busy_run(clients["owner"], "northwind")
    r, _ = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    assert r.status_code == 429 and r.json()["error"]["code"] == "team_capacity"
    assert int(r.headers["retry-after"]) > 0
    other, _ = await ask(clients["grace"], "What was Apple's revenue in fiscal 2024?")
    assert other.status_code == 200  # another team isn't affected
    async with clients["owner"].begin() as c:  # the run finishes: capacity is back
        await c.execute(text("update agent_runs set status = 'done' where id = :r"), {"r": run})
    again, _ = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    assert again.status_code == 200


async def test_global_cap_refuses_with_503(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"max_concurrent_runs": 1})
    await busy_run(clients["owner"], "contoso")
    r, _ = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    assert r.status_code == 503 and r.json()["error"]["code"] == "capacity"
    assert "retry-after" in r.headers


async def test_expired_leases_dont_count(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"max_concurrent_runs_per_team": 1})
    run = await busy_run(clients["owner"], "northwind")
    async with clients["owner"].begin() as c:  # its process died a while ago
        await c.execute(
            text("update agent_runs set lease_until = now() - interval '1 minute' where id = :r"),
            {"r": run},
        )
    r, _ = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    assert r.status_code == 200


async def test_a_burst_cannot_overshoot_the_cap(clients: dict[str, Any]) -> None:  # noqa: F811
    """Found by the load test: the pre-check and the insert raced; admission is atomic now."""

    class Slow(Scripted):
        async def chat(self, req: Any, **kw: Any) -> Any:
            await asyncio.sleep(0.5)
            return await super().chat(req, **kw)

    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"max_concurrent_runs_per_team": 2})
    runner = app.state.agent_runner
    runner._deps = replace(runner._deps, llm=Slow())
    rs = await asyncio.gather(
        *(ask(clients["ada"], "What was Apple's revenue in fiscal 2024?") for _ in range(6))
    )
    codes = sorted(r.status_code for r, _ in rs)
    assert codes == [200, 200, 429, 429, 429, 429]
