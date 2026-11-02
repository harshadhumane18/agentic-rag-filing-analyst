"""Streaming (M11 11.7): pings keep a quiet stream open, the run id is a header, and verified
claims stream before the answer."""

import asyncio
from dataclasses import replace
from typing import Any

from fastapi import FastAPI
from sqlalchemy import text

from filing_analyst.metrics import STREAM_SECONDS
from tests.integration.agent.test_api import Scripted, ask, clients, sse  # noqa: F401  # fixture


def _app(client: Any) -> FastAPI:
    return client._transport.app  # type: ignore[no-any-return]


class Slow(Scripted):
    async def chat(self, req: Any, **kw: Any) -> Any:
        if (req.messages[0].content or "").startswith("Plan the research"):
            await asyncio.sleep(0.4)  # a long LLM turn with nothing to report
        return await super().chat(req, **kw)


async def test_a_quiet_run_gets_pings(clients: dict[str, Any]) -> None:
    ada = clients["ada"]
    app = _app(ada)
    app.state.settings = app.state.settings.model_copy(update={"sse_ping_s": 0.1})
    runner = app.state.agent_runner
    runner._deps = replace(runner._deps, llm=Slow())
    r = await ada.post("/api/v1/ask", json={"question": "What was Apple's revenue in fiscal 2024?"})
    assert ": ping\n\n" in r.text
    assert sse(r.text)[-1]["type"] == "run_finished"  # pings don't disturb the events


async def test_the_run_id_is_a_header_and_claims_come_before_the_answer(
    clients: dict[str, Any],
) -> None:
    before = STREAM_SECONDS._sum.get()  # type: ignore[attr-defined]
    r, events = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    assert r.headers["x-run-id"] == events[0]["run_id"]
    types = [e["type"] for e in events]
    assert "claim" in types and types.index("verify") < types.index("claim") < types.index("answer")
    claim = events[types.index("claim")]
    assert (
        claim["text"] == "Apple's FY2024 revenue was $391.0 billion."
        and claim["claim_kind"] == "numeric"
    )
    assert STREAM_SECONDS._sum.get() > before  # type: ignore[attr-defined]


async def test_the_run_row_has_the_prompt_version(clients: dict[str, Any]) -> None:
    _, events = await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    runner = _app(clients["ada"]).state.agent_runner
    async with clients["owner"].connect() as c:
        stored = await c.scalar(
            text("select prompt_version from agent_runs where id = :r"), {"r": events[0]["run_id"]}
        )
    assert stored == runner.prompt_version and len(stored) == 12
