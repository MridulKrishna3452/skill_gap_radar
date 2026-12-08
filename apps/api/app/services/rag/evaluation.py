"""Retrieval quality on a labelled question set: recall@k, MRR and no-answer behaviour for
text-only, vector-only and hybrid retrieval. Pure metric functions plus a runner that needs a
database (used by tests/integration/test_rag_eval.py)."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.matching.embeddings import Embedder
from app.services.rag.indexer import sync_documents
from app.services.rag.retrieval import RetrievalConfig, retrieve
from app.services.rag.sources import DesiredDocument, platform_docs

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "rag"
MODES = ("text", "vector", "hybrid")


def recall_at_k(ranked: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """1.0 when any relevant document is in the top k, else 0.0 (every question here has one
    or two relevant documents, so 'any' and 'all' agree on single-answer questions)."""
    if not relevant:
        raise ValueError("recall needs at least one relevant document")
    return 1.0 if any(doc in relevant for doc in ranked[:k]) else 0.0


def reciprocal_rank(ranked: Sequence[str], relevant: Sequence[str]) -> float:
    for rank, doc in enumerate(ranked, start=1):
        if doc in relevant:
            return 1.0 / rank
    return 0.0


def dedupe(ranked: Sequence[str]) -> list[str]:
    """Several chunks may come from one document; rank documents by first appearance."""
    seen: set[str] = set()
    out = []
    for doc in ranked:
        if doc not in seen:
            seen.add(doc)
            out.append(doc)
    return out


@dataclass
class ModeResult:
    mode: str
    recall_at_5: float
    mrr: float
    no_answer_correct: float  # share of unanswerable questions that returned nothing
    answerable: int
    unanswerable: int
    misses: list[str]


def load_fixture() -> tuple[list[DesiredDocument], list[dict[str, Any]]]:
    corpus = json.loads((FIXTURES / "corpus.json").read_text(encoding="utf-8"))
    documents = [
        DesiredDocument("platform_doc", d["id"], d["title"], None, d["text"])
        for d in corpus["documents"]
    ]
    documents += [
        DesiredDocument("platform_doc", f"help:{d.source_ref}", d.title, None, d.text)
        for d in platform_docs()
    ]
    questions = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
    return documents, questions


async def evaluate_retrieval(
    factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    config: RetrievalConfig | None = None,
) -> list[ModeResult]:
    documents, questions = load_fixture()
    await sync_documents(factory, embedder, {"platform_doc": documents})
    cfg = config or RetrievalConfig(limit=10)
    results = []
    for mode in MODES:
        recalls, ranks, correct_none, misses = [], [], [], []
        for q in questions:
            async with factory() as session:
                hits = await retrieve(session, embedder, q["question"], config=cfg, mode=mode)
            ranked = dedupe([h.source_ref for h in hits])
            if not q["relevant"]:
                correct_none.append(1.0 if not ranked else 0.0)
                continue
            recalls.append(recall_at_k(ranked, q["relevant"], 5))
            ranks.append(reciprocal_rank(ranked, q["relevant"]))
            if recalls[-1] == 0.0:
                misses.append(q["question"])
        results.append(
            ModeResult(
                mode=mode,
                recall_at_5=sum(recalls) / len(recalls),
                mrr=sum(ranks) / len(ranks),
                no_answer_correct=sum(correct_none) / len(correct_none) if correct_none else 1.0,
                answerable=len(recalls),
                unanswerable=len(correct_none),
                misses=misses,
            )
        )
    return results
