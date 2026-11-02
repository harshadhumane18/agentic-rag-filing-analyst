"""The M4 agent as an eval pipeline: same golden set, judges and pins as naive and hybrid.

Each question runs the agent graph with an in-memory checkpointer in eval mode (approvals
auto-rejected). Durability has its own tests; the eval measures answers.
"""

import time
from dataclasses import asdict, replace
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.graph import build_graph, run_config
from filing_analyst.agent.prompts import prompt_version
from filing_analyst.agent.state import evidence_from_dict
from filing_analyst.answers.schema import Answer, ChunkRef
from filing_analyst.auth.principal import Principal
from filing_analyst.evals.golden import Question
from filing_analyst.evals.pipeline import PipelineOutput, RetrievedChunk, run_cost
from filing_analyst.evals.trajectory import trajectory
from filing_analyst.llm.config import Price
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import ChatRequest, ChatResponse
from filing_analyst.telemetry import get_tracer


class _Counting:
    """Every LLM call of one question, with its role (trajectory: model switches per role)."""

    def __init__(self, inner: ChatClient) -> None:
        self._inner = inner
        self.calls: list[tuple[str, ChatResponse]] = []

    async def chat(self, req: ChatRequest, *, role: str, **kw: Any) -> ChatResponse:
        resp = await self._inner.chat(req, role=role, **kw)
        self.calls.append((role, resp))
        return resp


class AgentPipeline:
    name = "agent"

    def __init__(self, deps: AgentDeps, prices: dict[str, Price] | None = None) -> None:
        self.chat_kwargs: dict[str, Any] = {}
        self._deps, self._prices = deps, prices or {}

    def config(self) -> dict[str, Any]:
        return {
            "pipeline": self.name,
            "budgets": asdict(self._deps.budgets),
            "retrieval": self._deps.retriever.config.config_dict()
            if self._deps.retriever
            else None,
            "tools": sorted(t.name for t in self._deps.registry.specs()),
            "prompt": prompt_version(self._deps.registry.specs()),  # a reworded prompt: new hash
        }

    async def _run(
        self, q: Question, principal: Principal | None
    ) -> tuple[dict[str, Any], list[tuple[str, ChatResponse]]]:
        counting = _Counting(self._deps.llm)
        deps = replace(
            self._deps,
            llm=counting,
            chat_kwargs=self.chat_kwargs,  # the runner pins models here
        )
        graph = build_graph(deps, InMemorySaver())
        # an eval failure is found in the trace UI by its question id
        with get_tracer("filing_analyst.evals").start_as_current_span(
            "eval.question", attributes={"fa.question_id": q.id, "fa.question_type": q.type}
        ):
            out = await graph.ainvoke(
                {"question": q.question, "history": [], "eval_mode": True},
                run_config(str(uuid4()), None, principal, eval_mode=True),
            )
        return out, counting.calls

    async def retrieve(self, q: Question, principal: Principal | None) -> list[RetrievedChunk]:
        out, _ = await self._run(q, principal)
        return _chunks(out)

    async def answer(self, q: Question, principal: Principal | None) -> PipelineOutput:
        started = time.perf_counter()
        out, made = await self._run(q, principal)
        calls = [r for _, r in made]
        usage = out.get("usage") or {}
        return PipelineOutput(
            answer=Answer.model_validate(out["answer"]),
            retrieved=_chunks(out),
            llm_calls=len(calls),
            tokens=int(usage.get("tokens", 0)),
            cost_usd=run_cost(self._prices, calls),
            latency_ms=int((time.perf_counter() - started) * 1000),
            cache_hits=sum(r.cached for r in calls),
            trajectory=trajectory(
                out.get("messages") or [], [(role, r.provider, r.model) for role, r in made], q
            ),
        )


def _chunks(out: dict[str, Any]) -> list[RetrievedChunk]:
    evidence = [evidence_from_dict(e) for e in out.get("evidence", [])]
    return [RetrievedChunk(e.ref, e.text, 1.0) for e in evidence if isinstance(e.ref, ChunkRef)]
