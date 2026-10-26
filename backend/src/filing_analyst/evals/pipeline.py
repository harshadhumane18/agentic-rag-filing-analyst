"""What an answering pipeline returns to the eval harness (shared by naive, hybrid, agent)."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from filing_analyst.answers.schema import Answer, ChunkRef
from filing_analyst.auth.principal import Principal
from filing_analyst.evals.golden import Question


@dataclass(frozen=True)
class RetrievedChunk:
    ref: ChunkRef
    text: str
    score: float
    stage_scores: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class PipelineOutput:
    answer: Answer
    retrieved: list[RetrievedChunk]
    llm_calls: int
    tokens: int
    cost_usd: Decimal | None
    latency_ms: int


class AnswerPipeline(Protocol):
    name: str

    chat_kwargs: dict[str, Any]

    def config(self) -> dict[str, Any]: ...

    async def retrieve(self, q: Question, principal: Principal | None) -> list[RetrievedChunk]: ...

    async def answer(self, q: Question, principal: Principal | None) -> PipelineOutput: ...
