"""Local CPU cross-encoder reranking (fastembed / ONNX). Blocking: callers use asyncio.to_thread."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from fastembed.rerank.cross_encoder import TextCrossEncoder


class Reranker(Protocol):
    def rerank(self, query: str, docs: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(
        self, model_name: str, cache_dir: Path, threads: int | None = None, batch_size: int = 32
    ) -> None:
        self.model_name, self._batch = model_name, batch_size
        self._model = TextCrossEncoder(
            model_name=model_name, cache_dir=str(cache_dir), threads=threads
        )

    def rerank(self, query: str, docs: Sequence[str]) -> list[float]:
        if not docs:
            return []
        return [float(s) for s in self._model.rerank(query, list(docs), batch_size=self._batch)]


class IdentityReranker:
    """Keeps the incoming order (descending scores); for tests and rerank-off comparisons."""

    def rerank(self, query: str, docs: Sequence[str]) -> list[float]:
        return [float(len(docs) - i) for i in range(len(docs))]
