from uuid import UUID

from hypothesis import given
from hypothesis import strategies as st

from filing_analyst.retrieval.retriever import select_with_quota

U = [UUID(int=i) for i in range(1, 20)]


def test_quota_keeps_minority_subquery() -> None:
    order = U[:10]  # global order: sub-query 0 dominates the top
    members = [set(U[:8]), {U[8], U[9]}]
    assert select_with_quota(order, members, 4) == [U[0], U[1], U[8], U[9]]


def test_no_quota_needed_for_single_subquery() -> None:
    assert select_with_quota(U[:5], [set(U[:5])], 3) == U[:3]


@given(st.integers(1, 10), st.lists(st.sets(st.sampled_from(U)), min_size=1, max_size=4))
def test_properties(k: int, members: list[set[UUID]]) -> None:
    order = [u for u in U if any(u in m for m in members)]
    chosen = select_with_quota(order, members, k)
    assert len(chosen) == min(k, len(order)) and len(set(chosen)) == len(chosen)
    assert chosen == [u for u in order if u in chosen]  # global order preserved
    quota = -(-k // len(members))
    for m in members:  # each sub-query gets its share when it has results and room allows
        if len(members) * quota <= k:
            assert len(m & set(chosen)) >= min(quota, len(m))
