from typing import Any

from filing_analyst.evals.benchmark import ROWS, BenchRow, TimedPipeline, render_benchmark
from filing_analyst.retrieval.types import RetrievalConfig


def test_rows_are_valid_cumulative_configs() -> None:
    configs = [RetrievalConfig.model_validate(cfg) for _, cfg in ROWS]
    assert configs[0].keyword is False and configs[0].auto_filters is False
    assert configs[0].rerank is False and configs[0].rewrite == "off"
    labels = [label for label, _ in ROWS]
    assert len(set(labels)) == len(labels)
    assert any(c.rewrite == "llm" for c in configs)


class Fake:
    name, chat_kwargs = "fake", {}

    def config(self) -> dict[str, Any]:
        return {"strategy": "section_tables"}

    async def retrieve(self, q: Any, principal: Any) -> list[Any]:
        return []

    async def answer(self, q: Any, principal: Any) -> Any:
        raise AssertionError


async def test_timed_pipeline_records_latency_and_delegates() -> None:
    t = TimedPipeline(Fake())  # type: ignore[arg-type]
    assert await t.retrieve(None, None) == [] and len(t.latencies_ms) == 1
    assert t.config() == {"strategy": "section_tables"} and t.name == "fake"
    t.latencies_ms[:] = [float(i) for i in range(1, 101)]
    assert (t.percentile(50), t.percentile(95)) == (50.0, 95.0)


def test_render_benchmark_table() -> None:
    est = {"value": 0.5, "lo": 0.4, "hi": 0.6, "n": 100}
    summary = {"overall": {"hit@5": est, "hit@10": est, "mrr": est}}
    md = render_benchmark([BenchRow("1 naive", "run-1", summary, 12.0, 30.0)], "Grid")
    assert "| 1 naive | 0.50 [0.40, 0.60] (n=100) |" in md and "| 12 | 30 | `run-1` |" in md
