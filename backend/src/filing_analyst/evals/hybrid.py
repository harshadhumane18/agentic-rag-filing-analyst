"""Hybrid pipeline: the composable Retriever + the naive pipeline's answer call."""

import time
from collections.abc import Callable
from typing import Any

from filing_analyst.auth.principal import Principal
from filing_analyst.evals.golden import Question
from filing_analyst.evals.naive import PROMPT_VERSION, answer_from_chunks
from filing_analyst.evals.pipeline import PipelineOutput, RetrievedChunk
from filing_analyst.llm.config import Price
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import DataClass
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.types import RetrievalQuery


class HybridPipeline:
    name = "hybrid"

    def __init__(
        self,
        retriever: Retriever,
        llm: ChatClient,
        data_class_for: Callable[[Question], DataClass],
        chat_kwargs: dict[str, Any] | None = None,
        k: int = 8,
        prices: dict[str, Price] | None = None,
    ) -> None:
        self._retriever, self._llm, self._dc, self.k = retriever, llm, data_class_for, k
        self.chat_kwargs, self.prices = chat_kwargs or {}, prices or {}

    def config(self) -> dict[str, Any]:
        return {
            "pipeline": self.name,
            **self._retriever.config.config_dict(),
            "k": self.k,
            "prompt": PROMPT_VERSION,
        }

    async def retrieve(self, q: Question, principal: Principal | None) -> list[RetrievedChunk]:
        return await self._retriever.search(RetrievalQuery(q.question, k=self.k), principal)

    async def answer(self, q: Question, principal: Principal | None) -> PipelineOutput:
        started = time.perf_counter()
        chunks = await self.retrieve(q, principal)
        return await answer_from_chunks(
            self._llm, q, chunks, principal, self._dc(q), self.chat_kwargs, started, self.prices
        )
