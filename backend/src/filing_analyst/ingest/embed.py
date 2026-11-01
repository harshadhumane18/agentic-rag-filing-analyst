"""Local CPU embeddings (fastembed / ONNX, no torch). bge-small-en-v1.5 → 384 dims."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from fastembed import TextEmbedding

from filing_analyst.config import Settings

COLUMN_DIM = 384  # chunks.embedding is vector(384)


class Embedder(Protocol):
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedder:
    def __init__(
        self,
        model_name: str,
        dim: int,
        cache_dir: Path,
        batch_size: int = 64,
        threads: int | None = None,
        device: str = "cpu",
    ) -> None:
        self.dim, self._batch = dim, batch_size
        if device == "cuda":
            _preload_cuda()
        self._model = TextEmbedding(
            model_name=model_name,
            cache_dir=str(cache_dir),
            threads=threads,
            cuda=device == "cuda",
        )
        if device == "cuda" and "CUDAExecutionProvider" not in _session_providers(self._model):
            # onnxruntime falls back to CPU when CUDA libraries fail to load: refuse instead
            raise ValueError("CUDA requested but the embedding session is not running on CUDA")
        probe = next(iter(self._model.embed(["dimension probe"])))
        if len(probe) != dim:
            raise ValueError(f"model {model_name} has dimension {len(probe)}, configured {dim}")

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(list(texts), batch_size=self._batch)]

    def embed_query(self, text: str) -> list[float]:
        return list(next(iter(self._model.query_embed(text))).tolist())


def _preload_cuda() -> None:
    """Load the pip-installed CUDA/cuDNN libraries (onnxruntime-gpu[cuda,cudnn]) before the
    session is created; they are not on the default library path."""
    try:
        import onnxruntime as ort  # type: ignore[import-untyped]
    except ImportError as exc:  # pragma: no cover - fastembed depends on onnxruntime
        raise ValueError("CUDA requested but onnxruntime is not installed") from exc
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        raise ValueError("CUDA requested but onnxruntime has no CUDAExecutionProvider")
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()


def _session_providers(model: TextEmbedding) -> list[str]:
    session = getattr(getattr(model, "model", None), "model", None)
    return list(session.get_providers()) if session is not None else []


def get_embedder(settings: Settings) -> Embedder:
    if settings.embedding_dim != COLUMN_DIM:
        raise ValueError(f"embedding_dim must be {COLUMN_DIM} to match chunks.embedding")
    return FastEmbedder(
        settings.embedding_model,
        settings.embedding_dim,
        settings.data_dir / "models",
        threads=settings.embedding_threads,
        device=settings.embedding_device,
    )
