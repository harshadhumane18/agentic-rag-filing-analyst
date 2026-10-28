import json
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import httpx
import pytest
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.runner import AgentRunner, reset_connection
from filing_analyst.auth.passwords import hash_password
from filing_analyst.llm.types import ChatResponse, ToolCall
from tests.conftest import DbUrls
from tests.factories import add_member, make_user
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, PW, SeedUser, build_app

PLAN = json.dumps({"steps": ["look up revenue"], "companies": ["Apple"]})
ANSWER = json.dumps(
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


class Scripted:
    """Replays one lookup conversation per question, however many questions are asked."""

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        system = req.messages[0].content or ""
        if system.startswith("Plan the research"):
            return reply(PLAN)
        if '"final_claim"' in system:  # the answer step's JSON contract, not its wording
            return reply(ANSWER)
        if req.messages[-1].role == "tool":
            return reply("done")
        call = ToolCall(
            id="c1",
            name="get_financial_fact",
            arguments={"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024},
        )
        return reply(calls=[call])


def sse(body: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


@pytest.fixture
async def clients(
    migrated_db: DbUrls,
    agent_deps: AgentDeps,
    single: SeedUser,
    contoso_admin: SeedUser,
    owner_engine: AsyncEngine,
) -> AsyncIterator[dict[str, Any]]:
    url = migrated_db.app.replace("postgresql+psycopg://", "postgresql://")
    pool = AsyncConnectionPool(
        url,
        kwargs={"autocommit": True, "row_factory": dict_row},
        reset=reset_connection,
        open=False,
    )
    await pool.open()
    app = build_app(migrated_db)
    app.state.agent_runner = AgentRunner(
        replace(agent_deps, llm=Scripted()), app.state.sessionmaker, pool
    )  # type: ignore[arg-type]
    app.state.agent_deps = app.state.agent_runner._deps
    async with owner_engine.connect() as c:
        northwind = (
            await c.execute(text("select id from tenants where slug = 'northwind'"))
        ).scalar_one()
    analyst = await make_user(owner_engine, "ann@northwind.test", hash_password(PW))
    await add_member(owner_engine, analyst, northwind, "analyst")
    async with client_for(app) as ada, client_for(app) as grace, client_for(app) as ann:
        await ada.post(LOGIN, json={"email": single.email, "password": single.password})
        await grace.post(
            LOGIN, json={"email": contoso_admin.email, "password": contoso_admin.password}
        )
        await ann.post(LOGIN, json={"email": "ann@northwind.test", "password": PW})
        yield {"ada": ada, "grace": grace, "ann": ann, "owner": owner_engine}
    await pool.close()


async def ask(
    c: httpx.AsyncClient, question: str, conversation_id: str | None = None
) -> tuple[httpx.Response, list[dict[str, Any]]]:
    r = await c.post("/api/v1/ask", json={"question": question, "conversation_id": conversation_id})
    return r, sse(r.text)


async def test_ask_streams_a_verified_answer_into_a_conversation(clients: dict[str, Any]) -> None:
    ada = clients["ada"]
    r, events = await ask(ada, "What was Apple's revenue in fiscal 2024?")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert events[0]["type"] == "run_started" and events[-1] == {
        **events[-1],
        "type": "run_finished",
        "status": "done",
    }
    answer = next(e for e in events if e["type"] == "answer")["answer"]
    assert answer["claims"][0]["verified"] and "[1]" in answer["answer_markdown"]
    run_id, conv = events[0]["run_id"], r.headers["x-conversation-id"]
    run = (await ada.get(f"/api/v1/runs/{run_id}")).json()
    assert run["status"] == "done" and run["answer"]["claims"]
    msgs = (await ada.get(f"/api/v1/conversations/{conv}/messages")).json()
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    # a follow-up in the same conversation carries the history
    r2, events2 = await ask(ada, "And in fiscal 2023?", conv)
    assert r2.headers["x-conversation-id"] == conv and events2[-1]["status"] == "done"
    replay = (await ada.get(f"/api/v1/runs/{run_id}/events")).json()
    assert [e["seq"] for e in replay] == [e["seq"] for e in events]


async def test_conversations_are_private_and_editable(clients: dict[str, Any]) -> None:
    ada, ann, grace = clients["ada"], clients["ann"], clients["grace"]
    conv = (await ada.post("/api/v1/conversations", json={"title": "Apple deep dive"})).json()
    assert (await ada.patch(f"/api/v1/conversations/{conv['id']}", json={"title": "AAPL"})).json()[
        "title"
    ] == "AAPL"
    assert [c["title"] for c in (await ada.get("/api/v1/conversations")).json()] == ["AAPL"]
    for other in (ann, grace):  # a teammate and another team
        assert (await other.get("/api/v1/conversations")).json() == []
        assert (await other.get(f"/api/v1/conversations/{conv['id']}/messages")).status_code == 404
    assert (await ada.delete(f"/api/v1/conversations/{conv['id']}")).status_code == 204
    assert (await ada.get("/api/v1/conversations")).json() == []


async def test_runs_and_sources_are_scoped(clients: dict[str, Any], agent_deps: AgentDeps) -> None:
    ada, ann, grace = clients["ada"], clients["ann"], clients["grace"]
    _, events = await ask(ada, "What was Apple's revenue in fiscal 2024?")
    run_id = events[0]["run_id"]
    assert (await ann.get(f"/api/v1/runs/{run_id}")).status_code == 404
    assert (await grace.post(f"/api/v1/runs/{run_id}/resume", json={})).status_code == 404
    fact_id = next(e for e in events if e["type"] == "answer")["answer"]["claims"][0]["citations"][
        0
    ]["fact_id"]
    fact = (await grace.get(f"/api/v1/sources/facts/{fact_id}")).json()  # public SEC data
    assert fact["value"] == "391035000000"
    async with clients["owner"].connect() as c:
        chunk = (
            await c.execute(text("select id from chunks where source_kind = 'filing' limit 1"))
        ).scalar_one()
    got = (await grace.get(f"/api/v1/sources/chunks/{chunk}")).json()
    assert got["source_kind"] == "filing" and got["text"]
    assert (
        await grace.get("/api/v1/sources/chunks/00000000-0000-0000-0000-000000000001")
    ).status_code == 404


async def test_only_admins_decide_approvals(clients: dict[str, Any]) -> None:
    ada, ann = clients["ada"], clients["ann"]
    async with clients["owner"].begin() as c:
        tenant, user = (
            await c.execute(
                text(
                    "select m.tenant_id, m.user_id from memberships m join users u on u.id = m.user_id where u.email = 'ann@northwind.test'"
                )
            )
        ).one()
        approval = (
            await c.execute(
                text(
                    "insert into approvals (tenant_id, requested_by, tool, args, status) values (:t, :u, 'ingest_company', '{\"ticker\": \"F\"}', 'pending') returning id"
                ),
                {"t": tenant, "u": user},
            )
        ).scalar_one()
    assert [a["id"] for a in (await ada.get("/api/v1/approvals?status=pending")).json()] == [
        str(approval)
    ]
    assert (await ann.post(f"/api/v1/approvals/{approval}/approve")).status_code == 403
    decided = (await ada.post(f"/api/v1/approvals/{approval}/approve")).json()
    assert decided["status"] == "approved" and decided["job_id"]
    assert (
        await ada.post(f"/api/v1/approvals/{approval}/reject")
    ).status_code == 409  # already decided
