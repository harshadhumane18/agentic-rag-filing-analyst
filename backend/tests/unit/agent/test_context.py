"""Agent context management (roadmap M11 11.4): the act transcript carries only what the model
needs; the evidence keeps everything."""

import asyncio
import time
from dataclasses import replace
from typing import Any

from filing_analyst.agent.tools.registry import Registry
from tests.unit.agent.test_graph import (
    ANSWER,
    REVENUE,
    ScriptedLlm,
    call,
    deps,
    empty_tool,
    fact_tool,
    plan,
    reply,
    run,
    tool,
)

Q = "What was Apple's revenue in fiscal 2024?"


def tool_messages(req: Any) -> list[str]:
    return [m.content or "" for m in req.messages if m.role == "tool"]


async def test_older_tool_rounds_become_stubs_with_their_evidence_ids() -> None:
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    await run(deps(llm), Q)
    third_act = llm.requests[3][0]  # plan, act, act, act(here), answer
    first, latest = tool_messages(third_act)
    assert (
        first.startswith("[get_financial_fact:") and "E1" in first and "391035000000" not in first
    )
    assert latest.startswith("1 fact") and "E1 (already gathered)" in latest  # stays whole


async def test_a_repeated_fact_reuses_its_evidence_id() -> None:
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    final, events = await run(deps(llm), Q)
    results = [p for k, p in events if k == "tool_result"]
    assert results[0]["evidence_ids"] == ["E1"] and results[1]["evidence_ids"] == ["E1"]
    assert len(final["evidence"]) == 1


async def test_read_only_tools_in_one_round_run_concurrently() -> None:
    async def slow(ctx: Any, a: Any) -> Any:
        await asyncio.sleep(0.4)
        return await fact_tool(ctx, a)

    reg = Registry([tool("get_financial_fact", slow), tool("search_documents", empty_tool)])
    both = reply(
        calls=[call("get_financial_fact", ticker="AAPL"), call("get_financial_fact", ticker="MSFT")]
    )
    llm = ScriptedLlm(plan("Apple"), both, reply("done"), ANSWER)
    started = time.monotonic()
    _, events = await run(replace(deps(llm), registry=reg), Q)
    assert time.monotonic() - started < 0.75  # two 0.4 s tools, not 0.8 s back to back
    assert [p["name"] for k, p in events if k == "tool_result"] == ["get_financial_fact"] * 2


async def test_an_oversized_prompt_is_stubbed_down() -> None:
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    await run(replace(deps(llm), max_prompt_tokens=50), Q)
    second_act = llm.requests[2][0]
    assert all(m.startswith("[") for m in tool_messages(second_act))  # even the latest round


async def test_memories_reach_the_answer_step() -> None:
    class Mem:
        async def relevant(self, *a: Any, **k: Any) -> list[str]:
            return ["Show margins in percent with one decimal."]

    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    from filing_analyst.auth.principal import Principal, Role

    who = Principal(REVENUE.fact_id, REVENUE.fact_id, Role.ANALYST, "session")
    await run(replace(deps(llm), memories=Mem()), Q, principal=who)
    answer_req = llm.requests[-1][0]
    assert (
        "one decimal" in answer_req.messages[-1].content
        and "<memory>" in answer_req.messages[-1].content
    )
