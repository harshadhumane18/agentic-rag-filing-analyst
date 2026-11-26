from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import pytest

from filing_analyst.retrieval import rerank as rerank_mod
from filing_analyst.retrieval.rerank import CrossEncoderReranker, IdentityReranker


def test_identity_preserves_order() -> None:
    scores = IdentityReranker().rerank("q", ["a", "b", "c"])
    assert len(scores) == 3 and scores == sorted(scores, reverse=True) and len(set(scores)) == 3
    assert IdentityReranker().rerank("q", []) == []


class FakeEncoder:
    calls: list[tuple[str, list[str]]] = []

    def __init__(
        self, model_name: str, cache_dir: str, threads: int | None, cuda: bool = False
    ) -> None:
        self.args = (model_name, cache_dir, threads)

    def rerank(self, query: str, documents: Iterable[str], **_: Any) -> Iterable[float]:
        docs = list(documents)
        FakeEncoder.calls.append((query, docs))
        return (float(len(d)) for d in docs)


def test_cross_encoder_scores_and_skips_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(rerank_mod, "TextCrossEncoder", FakeEncoder)
    r = CrossEncoderReranker("m", tmp_path, threads=2)
    docs: Sequence[str] = ["aa", "a", "aaa"]
    assert r.rerank("q", docs) == [2.0, 1.0, 3.0]
    assert r.rerank("q", []) == []
    assert FakeEncoder.calls == [("q", ["aa", "a", "aaa"])]


@pytest.mark.parametrize(("device", "cuda"), [("cpu", False), ("cuda", True)])
def test_the_reranker_runs_on_the_device_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, device: str, cuda: bool
) -> None:
    from filing_analyst.retrieval import rerank

    seen: dict[str, object] = {}

    class Fake:
        def __init__(self, **kw: object) -> None:
            seen.update(kw)

    monkeypatch.setattr(rerank, "TextCrossEncoder", Fake)
    monkeypatch.setattr(rerank, "_preload_cuda", lambda: None)
    monkeypatch.setattr(rerank, "_session_providers", lambda m: ["CUDAExecutionProvider"])
    rerank.CrossEncoderReranker("m", tmp_path, device=device)
    assert seen["cuda"] is cuda
    if cuda:  # a silent fall back to the CPU would ruin the latency: refuse
        monkeypatch.setattr(rerank, "_session_providers", lambda m: ["CPUExecutionProvider"])
        with pytest.raises(ValueError, match="CUDA"):
            rerank.CrossEncoderReranker("m", tmp_path, device=device)
