"""What an answering pipeline returns to the eval harness (shared by naive, hybrid, agent)."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from filing_analyst.answers.schema import Answer
from filing_analyst.auth.principal import Principal
from filing_analyst.evals.golden import Question
from filing_analyst.llm.accounting import cost_usd
from filing_analyst.llm.config import Price
from filing_analyst.llm.types import ChatResponse
from filing_analyst.retrieval.types import RetrievedChunk

__all__ = ["AnswerPipeline", "PipelineOutput", "RetrievedChunk", "run_cost"]


@dataclass(frozen=True)
class PipelineOutput:
    answer: Answer
    retrieved: list[RetrievedChunk]
    llm_calls: int
    tokens: int
    cost_usd: Decimal | None
    latency_ms: int
    cache_hits: int = 0  # LLM calls served from the cache (their latency isn't representative)
    trajectory: dict[str, Any] | None = None  # the agent's path (M12): tools, steps, switches


def run_cost(prices: dict[str, Price], responses: list[ChatResponse]) -> Decimal | None:
    """As-if-paid cost of every call (cached ones too: the cost of a cold run); None when any
    model has no list price."""
    costs = [cost_usd(prices, r.provider, r.model, r.usage) for r in responses]
    if not costs or any(c is None for c in costs):
        return None
    return sum((c for c in costs if c is not None), Decimal(0))


class AnswerPipeline(Protocol):
    name: str

    chat_kwargs: dict[str, Any]

    def config(self) -> dict[str, Any]: ...

    async def retrieve(self, q: Question, principal: Principal | None) -> list[RetrievedChunk]: ...

    async def answer(self, q: Question, principal: Principal | None) -> PipelineOutput: ...
