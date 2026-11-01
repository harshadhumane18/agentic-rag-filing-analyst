"""Reciprocal rank fusion: score(d) = Σ 1 / (k + rank_i(d)) over the lists containing d."""

from uuid import UUID


def rrf(rankings: dict[str, list[UUID]], k: int = 60) -> list[tuple[UUID, float, dict[str, int]]]:
    scores: dict[UUID, float] = {}
    ranks: dict[UUID, dict[str, int]] = {}
    for stage, ids in rankings.items():
        for rank, cid in enumerate(ids, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
            ranks.setdefault(cid, {})[stage] = rank
    # ties: better best-single-rank first, then id for determinism
    return sorted(
        ((cid, scores[cid], ranks[cid]) for cid in scores),
        key=lambda t: (-t[1], min(t[2].values()), t[0]),
    )
