from uuid import uuid4

from filing_analyst.evals.agent_pipeline import AgentPipeline
from filing_analyst.evals.golden import NumericExpected, Question
from filing_analyst.llm.config import RouteConfig
from tests.unit.agent.test_graph import ANSWER, ScriptedLlm, call, deps, plan, reply

Q = Question.model_validate(
    {
        "id": "lookup-001",
        "type": "lookup",
        "question": "What was Apple's revenue in fiscal 2024?",
        "tickers": ["AAPL"],
        "expected": NumericExpected(value=391035000000, unit="USD"),
    }
)


async def test_agent_pipeline_maps_a_run_to_pipeline_output() -> None:
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    p = AgentPipeline(deps(llm))
    pin = RouteConfig(provider="ollama", model="qwen2.5:7b-instruct")
    p.chat_kwargs["pin"] = pin  # the runner injects the pinned route here
    out = await p.answer(Q, None)
    assert not out.answer.abstained and out.answer.claims[0].verified
    assert out.llm_calls == 4 and out.tokens == 400 and out.latency_ms >= 0
    assert all(kw.get("pin") == pin for _, kw in llm.requests)
    assert p.config()["pipeline"] == "agent" and "budgets" in p.config()


_ = uuid4
