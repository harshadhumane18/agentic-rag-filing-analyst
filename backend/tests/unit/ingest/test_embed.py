import math

import pytest

from filing_analyst.ingest.embed import Embedder, get_embedder
from tests.embedders import HashEmbedder
from tests.helpers import test_settings


def test_hash_embedder_satisfies_protocol_and_is_deterministic() -> None:
    e: Embedder = HashEmbedder()
    a, b = e.embed_documents(["revenue grew", "revenue grew"])
    assert a == b and len(a) == 384 and math.isclose(sum(x * x for x in a), 1.0, rel_tol=1e-9)


def test_get_embedder_rejects_wrong_dimension() -> None:
    with pytest.raises(ValueError, match="384"):
        get_embedder(test_settings(embedding_dim=768))


def test_fastembedder_passes_thread_limit(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import filing_analyst.ingest.embed as embed

    seen: dict[str, object] = {}

    class FakeModel:
        def __init__(self, **kw: object) -> None:
            seen.update(kw)

        def embed(self, texts, batch_size=64):  # type: ignore[no-untyped-def]
            import numpy as np

            return iter([np.zeros(384) for _ in texts])

    monkeypatch.setattr(embed, "TextEmbedding", FakeModel)
    embed.FastEmbedder("m", 384, tmp_path, threads=8)
    assert seen["threads"] == 8


def test_chunk_strategies_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FA_CHUNK_STRATEGIES", '["section_tables"]')
    assert test_settings().chunk_strategies == ["section_tables"]
    monkeypatch.delenv("FA_CHUNK_STRATEGIES")
    assert test_settings().chunk_strategies == ["fixed", "section", "section_tables"]
