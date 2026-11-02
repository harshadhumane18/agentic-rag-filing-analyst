"""Load test (M11 11.10): 30 concurrent questions against the caps, over real HTTP.

The API is served by uvicorn on a local port with a scripted LLM (1 s per call, so runs
overlap the way real ones do). Two teams ask at once: past 4 running per team the API answers
429 team_capacity, past 8 overall 503 capacity, both with Retry-After; nothing else may fail,
and readiness stays healthy throughout. Run with `make load` (prints the numbers for
docs/reports/load.md).
"""

import asyncio
import json
import statistics
import time
from collections import Counter
from dataclasses import replace
from typing import Any

import httpx
import pytest
import uvicorn
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.runner import AgentRunner, reset_connection
from tests.conftest import DbUrls
from tests.integration.agent.test_api import Scripted
from tests.integration.conftest import LOGIN, SeedUser, build_app

pytestmark = pytest.mark.perf
N = 30
LLM_DELAY_S = 1.0


class SlowScripted(Scripted):
    async def chat(self, req: Any, **kw: Any) -> Any:
        await asyncio.sleep(LLM_DELAY_S)
        return await super().chat(req, **kw)


async def test_thirty_concurrent_questions(
    migrated_db: DbUrls,
    agent_deps: AgentDeps,
    single: SeedUser,
    contoso_admin: SeedUser,
    unused_tcp_port: int,
) -> None:
    app = build_app(migrated_db)
    settings = app.state.settings
    url = migrated_db.app.replace("postgresql+psycopg://", "postgresql://")
    pool = AsyncConnectionPool(
        url,
        min_size=2,
        max_size=settings.max_concurrent_runs + 2,
        kwargs={"autocommit": True, "row_factory": dict_row},
        reset=reset_connection,
        open=False,
    )
    await pool.open()
    app.state.agent_runner = AgentRunner(
        replace(agent_deps, llm=SlowScripted()), app.state.sessionmaker, pool
    )  # type: ignore[arg-type]
    app.state.agent_deps = app.state.agent_runner._deps
    server = uvicorn.Server(
        uvicorn.Config(app, port=unused_tcp_port, log_level="warning", lifespan="off")
    )
    serving = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110 - uvicorn exposes a flag, not an event
        await asyncio.sleep(0.05)
    base = f"http://127.0.0.1:{unused_tcp_port}"
    users = [single, contoso_admin]
    clients = [httpx.AsyncClient(base_url=base, timeout=120) for _ in users]
    for c, u in zip(clients, users, strict=True):
        assert (await c.post(LOGIN, json={"email": u.email, "password": u.password})).is_success

    results: list[tuple[int, float, str | None, str | None]] = []
    ready: list[tuple[int, float]] = []
    done = asyncio.Event()

    async def one(i: int) -> None:
        c = clients[i % len(clients)]
        t0 = time.monotonic()
        r = await c.post(
            "/api/v1/ask", json={"question": "What was Apple's revenue in fiscal 2024?"}
        )
        last = None
        if r.status_code == 200:
            frames = [ln[6:] for ln in r.text.splitlines() if ln.startswith("data: ")]
            last = json.loads(frames[-1])["status"] if frames else None
        results.append((r.status_code, time.monotonic() - t0, r.headers.get("retry-after"), last))

    async def probe() -> None:
        async with httpx.AsyncClient(base_url=base, timeout=10) as p:
            while not done.is_set():
                t0 = time.monotonic()
                r = await p.get("/health/ready")
                ready.append((r.status_code, time.monotonic() - t0))
                await asyncio.sleep(0.25)

    prober = asyncio.create_task(probe())
    t0 = time.monotonic()
    await asyncio.gather(*(one(i) for i in range(N)))
    wall = time.monotonic() - t0
    done.set()
    await prober
    for c in clients:
        await c.aclose()
    server.should_exit = True
    await serving
    await pool.close()

    codes = Counter(code for code, *_ in results)
    ok = [dt for code, dt, _, _ in results if code == 200]
    refused = [(code, ra) for code, _, ra, _ in results if code in (429, 503)]
    print(
        f"\nload: {N} concurrent /ask, 2 teams, scripted LLM {LLM_DELAY_S}s/call, "
        f"caps {settings.max_concurrent_runs} total / {settings.max_concurrent_runs_per_team} "
        f"per team\n"
        f"  wall {wall:.1f}s · statuses {dict(sorted(codes.items()))}\n"
        f"  answered: p50 {statistics.median(ok):.1f}s, max {max(ok):.1f}s · run outcomes "
        f"{dict(Counter(last for code, _, _, last in results if code == 200))}\n"
        f"  refused: {len(refused)}, all with Retry-After: {all(ra for _, ra in refused)}\n"
        f"  readiness: {len(ready)} probes, statuses {dict(Counter(c for c, _ in ready))}, "
        f"max {max(dt for _, dt in ready) * 1000:.0f} ms"
    )
    assert set(codes) <= {200, 429, 503}, codes  # no 5xx beyond the polite capacity answer
    assert ok and refused and all(ra for _, ra in refused)
    assert len(ok) <= settings.max_concurrent_runs  # all start at once: at most the cap run
    assert all(last == "done" for code, _, _, last in results if code == 200)
    assert all(c == 200 for c, _ in ready) and max(dt for _, dt in ready) < 1.0
