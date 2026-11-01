import math
from pathlib import Path

import pytest

from filing_analyst.ingest.embed import FastEmbedder

pytestmark = pytest.mark.model


def cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (
        math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    )


def test_bge_small_dimension_and_semantics(tmp_path: Path) -> None:
    e = FastEmbedder("BAAI/bge-small-en-v1.5", 384, Path.home() / ".cache" / "fastembed")
    rev, sales, weather = e.embed_documents(
        ["revenue increased", "sales grew", "the weather is cold"]
    )
    assert len(rev) == 384
    assert cos(rev, sales) > cos(rev, weather)
    q = e.embed_query("how did revenue change?")
    assert len(q) == 384 and cos(q, rev) > cos(q, weather)


def test_dimension_mismatch_detected() -> None:
    with pytest.raises(ValueError, match="dimension"):
        FastEmbedder("BAAI/bge-small-en-v1.5", 768, Path.home() / ".cache" / "fastembed")


def test_cuda_requested_without_gpu_runtime_fails_loudly() -> None:
    # The dev/CI venv has CPU-only onnxruntime: asking for CUDA must not silently use the CPU.
    with pytest.raises(ValueError, match="CUDA"):
        FastEmbedder(
            "BAAI/bge-small-en-v1.5", 384, Path.home() / ".cache" / "fastembed", device="cuda"
        )
