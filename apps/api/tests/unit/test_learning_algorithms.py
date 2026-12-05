import datetime
import itertools

import pytest
from pydantic import ValidationError

from app.api.v1.learning_schemas import (
    PrerequisiteCreateIn,
    ResourceCreateIn,
    RoadmapItemPatchIn,
    validate_https_url,
)
from app.services.learning.algorithms import (
    gap_fraction,
    prerequisite_depths,
    priority_weight,
    topological_order,
)


def test_learning_gap_weights_are_deterministic_and_conservative() -> None:
    assert gap_fraction("supported") == 0.5
    assert gap_fraction("resume_supported") == 0.5
    assert gap_fraction("related") == 0.75
    assert gap_fraction("missing") == 1.0
    assert gap_fraction("no_recorded_evidence") == 1.0
    assert gap_fraction("self_declared", 5) == 0.2
    assert gap_fraction("self_declared", 1) == 0.8
    assert gap_fraction("self_declared", None) == 0.6
    assert priority_weight(target_type="job", importance="required", gap=1, demand_share=0.8) == 1
    assert (
        priority_weight(target_type="job", importance="nice_to_have", gap=1, demand_share=0.8)
        == 0.4
    )
    assert (
        priority_weight(target_type="role", importance="required", gap=1, demand_share=0.2) == 1.2
    )
    assert (
        priority_weight(target_type="role", importance="role_core", gap=0.5, demand_share=None)
        == 0.5
    )


def test_topological_order_respects_edges_then_priority_and_stable_ties() -> None:
    priorities = {1: 0.1, 2: 1.0, 3: 1.0, 4: 0.5}
    edges = [(1, 2), (2, 4)]
    ordered = topological_order(priorities, edges)
    assert ordered == [3, 1, 2, 4]
    assert prerequisite_depths(ordered, edges) == {3: 0, 1: 0, 2: 1, 4: 2}


def test_topological_order_handles_multiple_prerequisites_duplicates_and_independent() -> None:
    priorities = {10: 0.3, 20: 0.9, 30: 0.9, 40: 1.0, 50: 0.4}
    edges = [(10, 40), (20, 40), (10, 40), (999, 40)]
    ordered = topological_order(priorities, edges)
    assert ordered.index(10) < ordered.index(40)
    assert ordered.index(20) < ordered.index(40)
    assert ordered[0] == 20
    assert prerequisite_depths(ordered, edges) == {30: 0, 20: 0, 50: 0, 10: 0, 40: 1}


def test_topological_order_rejects_self_loops_and_cycles() -> None:
    with pytest.raises(ValueError, match="own prerequisite"):
        topological_order({1: 1.0}, [(1, 1)])
    with pytest.raises(ValueError, match="cycle"):
        topological_order({1: 1, 2: 1}, [(1, 2), (2, 1)])
    with pytest.raises(ValueError, match="cycle"):
        topological_order({1: 1, 2: 1, 3: 1}, [(1, 2), (2, 3), (3, 1)])


def test_learning_schema_url_and_consistency_validation() -> None:
    assert validate_https_url("https://docs.python.org/3/") == "https://docs.python.org/3/"
    for bad in [
        "http://docs.python.org/3/",
        "https://localhost/docs",
        "https://127.0.0.1/docs",
        "https://10.0.0.5/internal",
        "https://user:pass@docs.python.org/",
        "https://intranet/docs",
        "https://printer.local/docs",
        "https://build.internal/docs",
        "https://[::1]/docs",
        "https://docs.python.org/a b",
        "javascript:alert(1)",
        "https://docs.python.org:8443/",
    ]:
        with pytest.raises(ValueError):
            validate_https_url(bad)

    with pytest.raises(ValidationError):
        ResourceCreateIn(
            title="Paid without currency",
            provider="Provider",
            canonical_url="https://example.org/course",
            resource_type="course",
            pricing_status="paid",
            cost_amount=None,
            currency=None,
            provenance="Admin curated",
            skill_slugs=["python"],
        )

    with pytest.raises(ValidationError):
        PrerequisiteCreateIn(
            prerequisite_skill="python",
            target_skill="python",
            source="curated",
        )

    with pytest.raises(ValidationError):
        PrerequisiteCreateIn(
            prerequisite_skill="python",
            target_skill="sql",
            source="cooccurrence",
            evidence_count=5,
            evidence_window_start=datetime.date(2026, 5, 1),
            evidence_window_end=datetime.date(2026, 4, 1),
        )

    with pytest.raises(ValidationError):
        RoadmapItemPatchIn(
            start_date=datetime.date(2026, 6, 10),
            target_date=datetime.date(2026, 6, 1),
        )


def test_order_respects_prerequisites_for_every_small_graph() -> None:
    """Exhaustive: every acyclic graph on five skills, under every priority ranking."""
    nodes = range(5)
    pairs = list(itertools.combinations(nodes, 2))
    rankings = list(itertools.permutations(nodes))
    checked = 0
    for mask in range(1 << len(pairs)):
        base = [pair for bit, pair in enumerate(pairs) if mask >> bit & 1]
        for labels in rankings:
            # Relabelling an ordered-pair graph covers every acyclic direction assignment.
            edges = [(labels[a], labels[b]) for a, b in base]
            priorities = {node: float(node % 3) for node in nodes}
            ordered = topological_order(priorities, edges)
            position = {node: index for index, node in enumerate(ordered)}
            assert sorted(ordered) == list(nodes)
            assert all(position[a] < position[b] for a, b in edges)
            # Each step takes the best skill that is ready: priority, then lower ID.
            done: set[int] = set()
            for node in ordered:
                ready = [
                    n for n in nodes if n not in done and all(a in done for a, b in edges if b == n)
                ]
                assert node == min(ready, key=lambda n: (-priorities[n], n))
                done.add(node)
            checked += 1
    assert checked == 1024 * 120
