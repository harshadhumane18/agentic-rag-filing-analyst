"""Local cross-encoder reranking (fastembed / ONNX, CPU or CUDA). Blocking: run in a thread."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from fastembed.rerank.cross_encoder import TextCrossEncoder

from filing_analyst.ingest.embed import _preload_cuda, _session_providers


class Reranker(Protocol):
    def rerank(self, query: str, docs: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(
        self,
        model_name: str,
        cache_dir: Path,
        threads: int | None = None,
        batch_size: int = 32,
        device: str = "cpu",
    ) -> None:
        self.model_name, self._batch = model_name, batch_size
        if device == "cuda":
            _preload_cuda()
        self._model = TextCrossEncoder(
            model_name=model_name, cache_dir=str(cache_dir), threads=threads, cuda=device == "cuda"
        )
        if device == "cuda" and "CUDAExecutionProvider" not in _session_providers(self._model):
            raise ValueError("CUDA requested but the rerank session is not running on CUDA")

    def rerank(self, query: str, docs: Sequence[str]) -> list[float]:
        if not docs:
            return []
        return [float(s) for s in self._model.rerank(query, list(docs), batch_size=self._batch)]


class IdentityReranker:
    """Keeps the incoming order (descending scores); for tests and rerank-off comparisons."""

    def rerank(self, query: str, docs: Sequence[str]) -> list[float]:
        return [float(len(docs) - i) for i in range(len(docs))]
