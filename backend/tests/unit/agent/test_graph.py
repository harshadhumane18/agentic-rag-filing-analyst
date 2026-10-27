import json
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from filing_analyst.agent.coverage import CoverageResult
from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.graph import build_graph, run_config
from filing_analyst.agent.state import Budgets, Evidence
from filing_analyst.agent.tools.registry import Registry, Tool, ToolContext, ToolResult
from filing_analyst.answers.schema import ChunkRef, FactRefModel
from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.llm.types import ChatResponse, ToolCall, Usage

REVENUE = FactRefModel(
    fact_id=UUID(int=7),
    concept="Revenues",
    company_cik="0000320193",
    period_end=date(2024, 9, 28),
    value=Decimal("391035000000"),
    unit="USD",
    filing_accession="a",
)


def reply(
    content: str | None = None, calls: list[ToolCall] | None = None, tokens: int = 100
) -> ChatResponse:
    return ChatResponse(
        content=content,
        tool_calls=calls or [],
        finish_reason="stop",
        usage=Usage(input_tokens=tokens, output_tokens=0),
        provider="fake",
        model="m",
        latency_ms=1,
    )


def call(name: str, **args: Any) -> ToolCall:
    return ToolCall(id=f"c{uuid4().hex[:6]}", name=name, arguments=args)


class ScriptedLlm:
    def __init__(self, *responses: ChatResponse) -> None:
        self.responses, self.requests = list(responses), []

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        self.requests.append((req, kw))
        return self.responses.pop(0)


class Args(BaseModel):
    ticker: str = "AAPL"
    query: str = ""


def tool(name: str, run: Callable[[ToolContext, Any], Awaitable[ToolResult]]) -> Tool:
    return Tool(name, name, Args, side_effect=False, run=run)


async def fact_tool(ctx: ToolContext, a: Args) -> ToolResult:
    return ToolResult(
        True, "1 fact", [Evidence("", REVENUE, "AAPL revenue FY2024: 391035000000 USD", "fact")]
    )


async def empty_tool(ctx: ToolContext, a: Args) -> ToolResult:
    return ToolResult(True, "0 passages", [])


class Cov:
    def __init__(self, status: str = "in_corpus") -> None:
        self.status = status

    async def resolve(self, name: str) -> CoverageResult:
        return CoverageResult(self.status, "AAPL", "0000320193", name)  # type: ignore[arg-type]


class Nli:
    def entailment(self, premise: str, hypothesis: str) -> float:
        return 0.9


DEFAULT_BUDGETS = Budgets()
COMPANIES = load_corpus(Path(__file__).resolve().parents[3] / "config" / "corpus.yaml").companies


def deps(
    llm: ScriptedLlm, budgets: Budgets = DEFAULT_BUDGETS, coverage: Cov | None = None
) -> AgentDeps:
    reg = Registry([tool("get_financial_fact", fact_tool), tool("search_documents", empty_tool)])
    return AgentDeps(
        llm=llm,
        sm_app=None,
        retriever=None,
        facts=None,
        calc=None,
        nli=Nli(),  # type: ignore[arg-type]
        coverage=coverage or Cov(),
        companies=COMPANIES,
        registry=reg,
        budgets=budgets,  # type: ignore[arg-type]
    )


def plan(*companies: str) -> ChatResponse:
    return reply(json.dumps({"steps": ["Look up revenue"], "companies": list(companies)}))


ANSWER = reply(
    json.dumps(
        {
            "answer": "Apple's revenue was $391.0 billion.",
            "abstain": False,
            "abstain_reason": None,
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


async def run(
    d: AgentDeps, question: str
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, **payload: Any) -> None:
        events.append((kind, payload))

    graph = build_graph(d, InMemorySaver())
    final = await graph.ainvoke(
        {"question": question, "history": []}, run_config(str(uuid4()), emit, principal=None)
    )
    return final, events


async def test_happy_path_lookup_is_verified_and_cited() -> None:
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    final, events = await run(deps(llm), "What was Apple's revenue in fiscal 2024?")
    answer = final["answer"]
    assert not answer["abstained"] and answer["claims"][0]["verified"]
    assert "[1]" in answer["answer_markdown"]
    kinds = [k for k, _ in events]
    assert kinds[:2] == ["guard", "plan"] and "tool_call" in kinds and "tool_result" in kinds
    assert kinds.index("verify") < kinds.index("answer")


async def test_advice_question_abstains_without_llm_calls() -> None:
    llm = ScriptedLlm()
    final, events = await run(deps(llm), "Should I buy Apple stock right now?")
    assert final["answer"]["abstained"] and final["answer"]["abstain_reason"] == "advice"
    assert llm.requests == [] and events[-1][0] == "abstain"


async def test_empty_search_replans_once_then_abstains() -> None:
    search = reply(calls=[call("search_documents", query="x")])
    llm = ScriptedLlm(plan("Apple"), search, plan("Apple"), search, reply("nothing found"))
    final, events = await run(deps(llm), "What did Apple say about zebras?")
    assert final["answer"]["abstained"]
    assert [k for k, _ in events].count("plan") == 2


async def test_step_budget_stops_the_loop() -> None:
    again = reply(calls=[call("get_financial_fact", ticker="AAPL")])
    llm = ScriptedLlm(plan("Apple"), again, again, ANSWER)
    final, events = await run(deps(llm, Budgets(max_steps=2)), "What was Apple's revenue?")
    assert [k for k, _ in events].count("tool_call") == 2
    assert not final["answer"]["abstained"]  # answers with the evidence it has


async def test_token_budget_stops_the_loop() -> None:
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")], tokens=5_000),
        ANSWER,
    )
    final, events = await run(deps(llm, Budgets(max_tokens=4_000)), "What was Apple's revenue?")
    assert [k for k, _ in events].count("tool_call") == 1 and not final["answer"]["abstained"]


async def test_unknown_company_abstains_not_in_corpus() -> None:
    llm = ScriptedLlm(plan("Acme Rocket Widgets"))
    final, _ = await run(
        deps(llm, coverage=Cov("unknown")), "What was Acme Rocket Widgets' revenue?"
    )
    assert final["answer"]["abstain_reason"] == "not_in_corpus"


async def test_unsupported_draft_claims_never_reach_the_answer() -> None:
    fabricated = reply(
        json.dumps(
            {
                "answer": "Revenue was $500 billion.",
                "abstain": False,
                "claims": [
                    {
                        "text": "Apple's revenue was $500 billion.",
                        "kind": "numeric",
                        "citations": ["E1"],
                    }
                ],
            }
        )
    )
    llm = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        fabricated,
    )
    final, events = await run(deps(llm), "What was Apple's revenue?")
    assert final["answer"]["abstained"] and "500" not in json.dumps(final["answer"])
    assert dict(events)["verify"]["removed"] == ["Apple's revenue was $500 billion."]


_ = ChunkRef
