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
