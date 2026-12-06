"""Pure, deterministic gap weights and prerequisite ordering."""

from __future__ import annotations

import heapq
from collections import defaultdict
from collections.abc import Iterable, Mapping

IMPORTANCE_WEIGHT = {
    "required": 1.0,
    "role_core": 1.0,
    "unspecified": 0.7,
    "nice_to_have": 0.4,
}
EVIDENCE_GAP = {"supported": 0.5, "resume_supported": 0.5, "related": 0.75, "missing": 1.0}
MIN_SELF_REPORTED_GAP = 0.2
# Forecast growth is in share points (0.03 = three percentage points). Only rising demand
# counts, and a single skill cannot add more than this, so one noisy forecast cannot dominate.
GROWTH_CAP = 0.25
DEFAULT_GROWTH_WEIGHT = 0.5


def growth_term(growth: float | None, weight: float = DEFAULT_GROWTH_WEIGHT) -> float:
    """lambda * clamp(growth, 0, GROWTH_CAP); zero without a publishable forecast."""
    if growth is None:
        return 0.0
    return weight * min(max(growth, 0.0), GROWTH_CAP)


def gap_fraction(evidence_state: str, proficiency: int | None = None) -> float:
    """Return learning need, not an estimate of mastery.

    A resume mention retains a 0.5 learning need because a mention does not prove depth.
    Self-reported proficiency reduces priority modestly but is kept visibly self-reported.
    A missing record means no evidence was found, not that the student knows nothing.
    """
    if evidence_state == "self_declared":
        if proficiency is None or not 1 <= proficiency <= 5:
            return 0.6
        return max(MIN_SELF_REPORTED_GAP, (5 - proficiency) / 5)
    return EVIDENCE_GAP.get(evidence_state, 1.0)


def priority_weight(
    *,
    target_type: str,
    importance: str,
    gap: float,
    demand_share: float | None,
    forecast_growth: float | None = None,
    growth_weight: float = DEFAULT_GROWTH_WEIGHT,
) -> float:
    """Weight job gaps by requirement importance; add observed demand for role gaps.

    Job formula: gap_fraction * requirement_weight.
    Role formula: gap_fraction * (role_skill_weight + observed_demand_share
    + growth_weight * clamp(forecast_growth, 0, GROWTH_CAP)).
    For low-sample or absent demand, demand_share is None and contributes zero. Forecast growth
    is passed only for a publishable forecast; without one it is None and the result is exactly
    the Phase 5 value.
    """
    base = IMPORTANCE_WEIGHT.get(importance, IMPORTANCE_WEIGHT["unspecified"])
    demand_factor = (demand_share or 0.0) if target_type == "role" else 0.0
    factor = base + demand_factor
    if target_type == "role":
        factor += growth_term(forecast_growth, growth_weight)
    return round(gap * factor, 8)


def topological_order(
    priorities: Mapping[int, float], edges: Iterable[tuple[int, int]]
) -> list[int]:
    """Kahn ordering with priority descending then skill ID ascending for stable ties."""
    nodes = set(priorities)
    outgoing: dict[int, set[int]] = defaultdict(set)
    indegree = {node: 0 for node in nodes}
    for prerequisite, target in edges:
        if prerequisite == target:
            raise ValueError("A skill cannot be its own prerequisite")
        if prerequisite not in nodes or target not in nodes:
            continue
        if target not in outgoing[prerequisite]:
            outgoing[prerequisite].add(target)
            indegree[target] += 1

    ready = [(-priorities[node], node) for node in nodes if indegree[node] == 0]
    heapq.heapify(ready)
    result: list[int] = []
    while ready:
        _, node = heapq.heappop(ready)
        result.append(node)
        for target in sorted(outgoing[node]):
            indegree[target] -= 1
            if indegree[target] == 0:
                heapq.heappush(ready, (-priorities[target], target))
    if len(result) != len(nodes):
        raise ValueError("Approved prerequisite relationships contain a cycle")
    return result


def prerequisite_depths(ordered: list[int], edges: Iterable[tuple[int, int]]) -> dict[int, int]:
    """Return dependency wave number for each already topologically ordered skill."""
    nodes = set(ordered)
    parents: dict[int, set[int]] = defaultdict(set)
    for prerequisite, target in edges:
        if prerequisite in nodes and target in nodes:
            parents[target].add(prerequisite)
    depth: dict[int, int] = {}
    for node in ordered:
        depth[node] = max((depth[p] + 1 for p in parents[node]), default=0)
    return depth
