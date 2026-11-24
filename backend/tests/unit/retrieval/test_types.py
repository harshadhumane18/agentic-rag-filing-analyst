import dataclasses
from pathlib import Path

import pytest

from filing_analyst.retrieval.types import (
    Filters,
    RetrievalConfig,
    RetrievalQuery,
    load_retrieval_config,
)


def test_defaults_and_frozen() -> None:
    c = RetrievalConfig()
    assert (
        c.strategy,
        c.keyword,
        c.vector,
        c.fusion_k,
        c.candidates,
        c.rerank,
        c.rewrite,
        c.auto_filters,
    ) == ("section_tables", True, True, 60, 30, True, "rules", True)
    q = RetrievalQuery(text="x")
    assert q.k == 8 and q.filters == Filters()
    with pytest.raises(dataclasses.FrozenInstanceError):
        q.k = 3  # type: ignore[misc]


def test_yaml_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "retrieval.yaml"
    p.write_text("strategy: section\nrerank: false\nrewrite: off\nbenchmark_run: abc\n")
    c = load_retrieval_config(p)
    assert (c.strategy, c.rerank, c.rewrite) == ("section", False, "off")
    assert c.config_dict()["strategy"] == "section"


def test_merge_filters_explicit_wins() -> None:
    a = Filters(tickers=frozenset({"AAPL"}), fiscal_years=frozenset({2024}))
    b = Filters(tickers=frozenset({"MSFT"}), section_keys=frozenset({"1A"}))
    m = a.merged_over(b)
    assert m.tickers == {"AAPL"} and m.section_keys == {"1A"} and m.fiscal_years == {2024}


def test_retrieved_chunk_reexport() -> None:
    from filing_analyst.evals.pipeline import RetrievedChunk as A
    from filing_analyst.retrieval.types import RetrievedChunk as B

    assert A is B


def test_the_gpu_retrieval_config_only_turns_the_reranker_on() -> None:
    from pathlib import Path

    from filing_analyst.retrieval.types import load_retrieval_config

    root = Path(__file__).resolve().parents[3] / "config"
    cpu = load_retrieval_config(root / "retrieval.yaml").model_dump()
    gpu = load_retrieval_config(root / "retrieval.gpu.yaml").model_dump()
    assert (cpu.pop("rerank"), gpu.pop("rerank")) == (False, True)
    assert cpu == gpu and gpu["rerank_model"] == "BAAI/bge-reranker-base"
