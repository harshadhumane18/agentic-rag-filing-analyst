"""One deadline end to end (roadmap M11 11.3): every LLM call and tool gets only the time left
in the run's budget, so a hung provider can't keep a run (and its connection) alive."""

import asyncio
import time
from dataclasses import replace
from typing import Any

from filing_analyst.agent.state import Budgets
from filing_analyst.agent.tools.registry import Registry
from tests.unit.agent.test_graph import (
    ANSWER,
    ScriptedLlm,
    call,
    deps,
    fact_tool,
    plan,
    reply,
    run,
    tool,
)


class Hangs(ScriptedLlm):
    """Answers from the script until `hang_at`, then never answers."""

    def __init__(self, hang_at: int, *responses: Any) -> None:
        super().__init__(*responses)
        self.hang_at, self.n = hang_at, 0

    async def chat(self, req: Any, **kw: Any) -> Any:
        self.n += 1
        if self.n >= self.hang_at:
            await asyncio.sleep(60)
        return await super().chat(req, **kw)


BUDGET = Budgets(max_steps=8, max_tokens=50_000, max_seconds=1.0)


async def test_a_hung_planner_ends_the_run_by_its_deadline() -> None:
    d = replace(deps(Hangs(1)), budgets=BUDGET)
    started = time.monotonic()
    final, _ = await run(d, "What was Apple's revenue in fiscal 2024?")
    assert time.monotonic() - started < BUDGET.max_seconds + 2
    assert final["answer"]["abstain_reason"] == "time_budget_exhausted"


async def test_a_hung_answer_step_after_evidence_ends_by_its_deadline() -> None:
    llm = Hangs(
        4,
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    d = replace(deps(llm), budgets=BUDGET)
    started = time.monotonic()
    final, _ = await run(d, "What was Apple's revenue in fiscal 2024?")
    assert time.monotonic() - started < BUDGET.max_seconds + 2
    assert (
        final["answer"]["abstained"]
        and final["answer"]["abstain_reason"] == "time_budget_exhausted"
    )


async def test_a_hung_tool_is_cut_off() -> None:
    async def hung(ctx: Any, a: Any) -> Any:
        await asyncio.sleep(60)

    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    d = replace(deps(llm), budgets=BUDGET, registry=Registry([tool("get_financial_fact", hung)]))
    started = time.monotonic()
    final, _ = await run(d, "What was Apple's revenue in fiscal 2024?")
    assert time.monotonic() - started < BUDGET.max_seconds + 2
    assert final["answer"]["abstained"]
    _ = fact_tool


async def test_running_out_while_gathering_still_answers_with_the_evidence() -> None:
    """The gathering steps stop early enough to leave the answer step its own share."""

    async def hung(ctx: Any, a: Any) -> Any:
        await asyncio.sleep(60)

    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply(calls=[call("search_documents", query="revenue")]),
        ANSWER,
    )
    reg = Registry([tool("get_financial_fact", fact_tool), tool("search_documents", hung)])
    d = replace(deps(llm), budgets=BUDGET, registry=reg)
    started = time.monotonic()
    final, _ = await run(d, "What was Apple's revenue in fiscal 2024?")
    assert time.monotonic() - started < BUDGET.max_seconds + 2
    assert not final["answer"]["abstained"], final["answer"]
    assert "391" in final["answer"]["answer_markdown"]


async def test_the_time_limit_reads_as_a_sentence() -> None:
    d = replace(deps(Hangs(1)), budgets=BUDGET)
    final, _ = await run(d, "What was Apple's revenue in fiscal 2024?")
    assert final["answer"]["answer_markdown"].startswith("This question took longer")
