"""Retrieval quality on the labelled synthetic fixture corpus.

Fast path (default): the deterministic hashing embedder, so CI needs no model download. It
measures lexical retrieval plus mechanics. For the real numbers, run locally with the real
model:  RAG_EVAL_REAL=1 RAG_EVAL_REPORT=reports/rag_retrieval_eval.json pytest
tests/integration/test_rag_eval.py -s
"""

import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.services.matching.embeddings import Embedder, HashingEmbedder, get_embedder
from app.services.rag.evaluation import (
    ModeResult,
    dedupe,
    evaluate_retrieval,
    load_fixture,
    recall_at_k,
    reciprocal_rank,
)

pytestmark = pytest.mark.integration
HASHING_RECALL_FLOOR = 0.6
REAL_RECALL_FLOOR = 0.9  # measured 1.000 with the real model (docs/metrics.md)


def write_report(path: Path, model: str, results: dict[str, ModeResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "embedder": model,
        "corpus": "synthetic fixture corpus (tests/fixtures/rag)",
        "results": [asdict(r) for r in results.values()],
    }
    path.write_text(json.dumps(payload, indent=1), encoding="utf-8")


def test_metric_functions() -> None:
    assert recall_at_k(["a", "b", "c"], ["c"], 3) == 1.0
    assert recall_at_k(["a", "b", "c"], ["c"], 2) == 0.0
    assert reciprocal_rank(["a", "b", "c"], ["b", "c"]) == 0.5
    assert reciprocal_rank(["a"], ["z"]) == 0.0
    assert dedupe(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]
    with pytest.raises(ValueError):
        recall_at_k(["a"], [], 1)


def test_fixture_is_well_formed() -> None:
    documents, questions = load_fixture()
    ids = {d.source_ref for d in documents}
    assert len(ids) == len(documents) >= 38
    assert len(questions) >= 30
    for q in questions:
        assert set(q["relevant"]) <= ids
    assert any(not q["relevant"] for q in questions)  # unanswerable questions exist


async def test_retrieval_quality(factory: async_sessionmaker[AsyncSession]) -> None:
    real = os.getenv("RAG_EVAL_REAL") == "1"
    embedder: Embedder = (
        get_embedder(Settings(ENV="test", EMBEDDING_BACKEND="fastembed"))
        if real
        else HashingEmbedder()
    )
    results = {r.mode: r for r in await evaluate_retrieval(factory, embedder)}

    report = os.getenv("RAG_EVAL_REPORT")
    if report:
        write_report(Path(report), embedder.model_name, results)
    for r in results.values():
        print(
            f"{embedder.model_name:>34} {r.mode:>7} recall@5={r.recall_at_5:.3f} "
            f"mrr={r.mrr:.3f} no_answer={r.no_answer_correct:.2f} misses={len(r.misses)}"
        )

    hybrid, text = results["hybrid"], results["text"]
    # Hybrid must never be worse than text-only on recall. The floors below are regression
    # guards set from measurements (docs/metrics.md), not quality claims: the hashing embedder
    # has no semantics, so its floor only protects the mechanics.
    assert hybrid.recall_at_5 >= text.recall_at_5
    assert hybrid.recall_at_5 >= (REAL_RECALL_FLOOR if real else HASHING_RECALL_FLOOR)
    assert hybrid.no_answer_correct >= 0.6
