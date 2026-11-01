import time
from pathlib import Path

import pytest

from filing_analyst.retrieval.rerank import CrossEncoderReranker

pytestmark = pytest.mark.model

QUERY = "What drove iPhone revenue?"
RELEVANT = (
    "iPhone net sales increased during 2024 compared to 2023, driven primarily by higher net "
    "sales of Pro models."
)
IRRELEVANT = "The Company's headquarters are located in Cupertino, California."


@pytest.mark.parametrize("model", ["Xenova/ms-marco-MiniLM-L-6-v2", "BAAI/bge-reranker-base"])
def test_relevant_passage_ranks_higher(model: str) -> None:
    r = CrossEncoderReranker(model, Path.home() / ".cache" / "fastembed", threads=None)
    rel, irr = r.rerank(QUERY, [RELEVANT, IRRELEVANT])
    assert rel > irr
    docs = [RELEVANT, IRRELEVANT] * 15  # 30 pairs: the default candidate count
    t0 = time.perf_counter()
    r.rerank(QUERY, docs)
    print(f"\n{model}: 30 pairs in {(time.perf_counter() - t0) * 1000:.0f} ms")
