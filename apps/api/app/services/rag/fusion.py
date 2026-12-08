"""Reciprocal rank fusion of several ranked lists."""

from collections.abc import Hashable, Sequence

RRF_K = 60


def reciprocal_rank_fusion[K: Hashable](
    rankings: Sequence[Sequence[K]], *, k: int = RRF_K
) -> list[tuple[K, float]]:
    """score(item) = sum over lists of 1 / (k + rank), rank starting at 1. An item that appears
    in several lists beats one that tops a single list only when its ranks are good enough.
    Ties break by the item's first appearance, so the order is deterministic. A repeated item
    within one list counts once, at its best rank."""
    scores: dict[K, float] = {}
    first_seen: dict[K, int] = {}
    for ranking in rankings:
        seen: set[K] = set()
        for rank, item in enumerate(ranking, start=1):
            if item in seen:
                continue
            seen.add(item)
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
            first_seen.setdefault(item, len(first_seen))
    return sorted(scores.items(), key=lambda pair: (-pair[1], first_seen[pair[0]]))
