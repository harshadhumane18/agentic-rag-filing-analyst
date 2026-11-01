"""Errors and readiness (M11 11.8): a failure's details stay in the logs and the run row, the
client sees a code; readiness flips while draining; /health/deps reports each dependency."""

from dataclasses import replace
from typing import Any

from sqlalchemy import text

from filing_analyst.llm.errors import AllProvidersFailedError, ErrorKind
from tests.helpers import client_for
from tests.integration.agent.test_api import Scripted, ask, clients  # noqa: F401  # fixture
from tests.integration.conftest import build_app

SECRET = "password=hunter2 host=db-internal:5432"


class Crashing(Scripted):
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def chat(self, req: Any, **kw: Any) -> Any:
        if '"final_claim"' in (req.messages[0].content or ""):
            raise self.exc
        return await super().chat(req, **kw)


def _use(clients: dict[str, Any], llm: Any) -> None:
    runner = clients["ada"]._transport.app.state.agent_runner
    runner._deps = replace(runner._deps, llm=llm)


async def test_an_internal_error_reaches_the_client_as_a_code(clients: dict[str, Any]) -> None:
    _use(clients, Crashing(RuntimeError(SECRET)))
    r, events = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    assert SECRET not in r.text and "hunter2" not in r.text
    err = next(e for e in events if e["type"] == "error")
    assert err["code"] == "internal_error"
    assert events[-1]["type"] == "run_finished" and events[-1]["status"] == "failed"
    run = (await clients["ada"].get(f"/api/v1/runs/{err['run_id']}")).json()
    assert run["status"] == "failed" and run["error"] == "internal_error"
    async with clients["owner"].connect() as c:
        stored = await c.scalar(
            text("select error from agent_runs where id = :r"), {"r": err["run_id"]}
        )
    assert "hunter2" in stored  # the details are kept for operators


async def test_every_provider_down_is_its_own_code(clients: dict[str, Any]) -> None:
    _use(clients, Crashing(AllProvidersFailedError([("groq", "m", ErrorKind.SERVER)])))
    _, events = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    err = next(e for e in events if e["type"] == "error")
    assert err["code"] == "provider_unavailable" and "groq" not in err["message"]


async def test_readiness_flips_while_draining(migrated_db: Any) -> None:
    class Draining:
        draining = True

    app = build_app(migrated_db)
    async with client_for(app) as c:
        assert (await c.get("/health/ready")).status_code == 200
        app.state.agent_runner = Draining()
        r = await c.get("/health/ready")
    assert r.status_code == 503 and r.json()["error"]["code"] == "draining"


async def test_deps_reports_an_open_breaker_as_degraded(migrated_db: Any) -> None:
    app = build_app(migrated_db)
    llm = app.state.llm
    b = llm._breaker("groq", "openai/gpt-oss-120b")
    for _ in range(10):
        b.record_failure()
    async with client_for(app) as c:
        body = (await c.get("/health/deps")).json()
    assert body["status"] == "degraded"
    assert body["checks"]["db"] == "ok"
    assert body["checks"]["llm"]["groq/openai/gpt-oss-120b"] == "open"
