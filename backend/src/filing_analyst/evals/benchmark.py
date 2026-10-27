"""Retrieval benchmark (M3): the retrieval tier over a grid of stage toggles, with latency.

Each row is a normal eval run (stored in eval_runs), so every number in the report links to a
run id. Rows are cumulative: each adds one stage to the row before it, so a row's delta is
that stage's contribution.
"""

import math
import time
from dataclasses import dataclass, field
from typing import Any

from filing_analyst.auth.principal import Principal
from filing_analyst.evals.golden import Question
from filing_analyst.evals.pipeline import AnswerPipeline, PipelineOutput, RetrievedChunk
from filing_analyst.evals.report import _fmt

MINILM = "Xenova/ms-marco-MiniLM-L-6-v2"
BGE_BASE = "BAAI/bge-reranker-base"
_NAIVE: dict[str, Any] = {
    "keyword": False,
    "vector": True,
    "auto_filters": False,
    "rewrite": "off",
    "rerank": False,
}
_FILTERS = _NAIVE | {"auto_filters": True}
_HYBRID = _FILTERS | {"keyword": True}
_RERANK = _HYBRID | {"rerank": True, "rerank_model": MINILM}
ROWS: list[tuple[str, dict[str, Any]]] = [
    ("1 naive: vector only", _NAIVE),
    ("2 + metadata filters", _FILTERS),
    ("3 + keyword search (hybrid, RRF)", _HYBRID),
    ("4a + rerank (MiniLM-L6)", _RERANK),
    ("4b + rerank (bge-reranker-base)", _HYBRID | {"rerank": True, "rerank_model": BGE_BASE}),
    ("5 + rules rewrite", _RERANK | {"rewrite": "rules"}),
    ("6 + LLM rewrite", _RERANK | {"rewrite": "llm"}),
]


class TimedPipeline:
    """Delegates to a pipeline and records the wall time of every retrieve call."""

    def __init__(self, inner: AnswerPipeline) -> None:
        self._inner = inner
        self.name, self.chat_kwargs = inner.name, inner.chat_kwargs
        self.latencies_ms: list[float] = []

    def config(self) -> dict[str, Any]:
        return self._inner.config()

    async def retrieve(self, q: Question, principal: Principal | None) -> list[RetrievedChunk]:
        started = time.perf_counter()
        try:
            return await self._inner.retrieve(q, principal)
        finally:
            self.latencies_ms.append((time.perf_counter() - started) * 1000)

    async def answer(self, q: Question, principal: Principal | None) -> PipelineOutput:
        return await self._inner.answer(q, principal)

    def percentile(self, p: float) -> float:
        if not self.latencies_ms:
            return 0.0
        ordered = sorted(self.latencies_ms)
        return ordered[min(len(ordered) - 1, math.ceil(p / 100 * len(ordered)) - 1)]


@dataclass(frozen=True)
class BenchRow:
    label: str
    run_id: str
    summary: dict[str, Any]
    p50_ms: float
    p95_ms: float
    extra: dict[str, Any] = field(default_factory=dict)


def render_benchmark(rows: list[BenchRow], title: str) -> str:
    lines = [
        f"### {title}",
        "",
        "| Configuration | hit@5 | hit@10 | MRR | p50 ms | p95 ms | Run |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        o = r.summary.get("overall", {})
        lines.append(
            f"| {r.label} | {_fmt(o.get('hit@5'))} | {_fmt(o.get('hit@10'))} | "
            f"{_fmt(o.get('mrr'))} | {r.p50_ms:.0f} | {r.p95_ms:.0f} | `{r.run_id}` |"
        )
    return "\n".join(lines) + "\n"
