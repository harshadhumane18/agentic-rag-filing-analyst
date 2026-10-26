from uuid import UUID

from hypothesis import given
from hypothesis import strategies as st

from filing_analyst.retrieval.fusion import rrf

A, B, C, D = (UUID(int=i) for i in range(1, 5))


def test_known_example() -> None:
    fused = rrf({"keyword": [A, B, C], "vector": [B, D]}, k=60)
    assert [f[0] for f in fused] == [B, A, D, C]
    assert abs(fused[0][1] - (1 / 62 + 1 / 61)) < 1e-12
    assert fused[0][2] == {"keyword": 2, "vector": 1}


def test_rrf_with_empty_side() -> None:
    assert [f[0] for f in rrf({"keyword": [], "vector": [C, A]})] == [C, A]
    assert rrf({"keyword": [], "vector": []}) == []


ids = st.lists(st.integers(1, 40).map(lambda i: UUID(int=i)), unique=True, max_size=15)


@given(ids, ids)
def test_properties(a: list[UUID], b: list[UUID]) -> None:
    fused = rrf({"x": a, "y": b})
    assert sorted(f[0] for f in fused) == sorted(set(a) | set(b))
    assert fused == rrf({"x": a, "y": b})
    pos = {f[0]: i for i, f in enumerate(fused)}
    for u in set(a) & set(b):
        for v in set(a) ^ set(b):
            if (a.index(u) if u in a else 99) <= (a.index(v) if v in a else 99) and (
                b.index(u) if u in b else 99
            ) <= (b.index(v) if v in b else 99):
                assert pos[u] < pos[v]
