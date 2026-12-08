"""Hybrid retrieval: PostgreSQL full-text search and pgvector similarity, fused by rank.

Only eligible sources are searched (approved, current, counted). Retrieved text is returned as
data for the model to read; nothing here is ever an instruction.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RagChunk, RagDocument
from app.services.matching.embeddings import Embedder
from app.services.rag.fusion import RRF_K, reciprocal_rank_fusion
from app.services.rag.sources import eligible_clause

MAX_QUERY_CHARS = 500


@dataclass(frozen=True)
class RetrievalConfig:
    candidates: int = 20  # taken from each ranking before fusion
    limit: int = 6
    rrf_k: int = RRF_K
    min_similarity: float = 0.30  # a vector-only hit below this is not a real match


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: int
    document_id: int
    source_type: str
    source_ref: str
    title: str
    url: str | None
    text: str
    score: float
    text_rank: int | None
    vector_rank: int | None
    similarity: float | None


async def retrieve(
    session: AsyncSession,
    embedder: Embedder,
    query: str,
    *,
    config: RetrievalConfig | None = None,
    source_types: Sequence[str] | None = None,
    mode: str = "hybrid",
) -> list[RetrievedChunk]:
    """`mode` is "hybrid" (default), "text" or "vector"; the others exist for evaluation."""
    cfg = config or RetrievalConfig()
    q = " ".join(query.split())[:MAX_QUERY_CHARS]
    if not q:
        return []
    base = [eligible_clause()]
    if source_types:
        base.append(RagDocument.source_type.in_(source_types))

    text_ids: list[int] = []
    if mode in ("hybrid", "text"):
        tsq = func.websearch_to_tsquery("english", q)
        text_rows = await session.execute(
            select(RagChunk.id)
            .join(RagDocument, RagDocument.id == RagChunk.document_id)
            .where(*base, RagChunk.tsv.op("@@")(tsq))
            .order_by(func.ts_rank_cd(RagChunk.tsv, tsq).desc(), RagChunk.id)
            .limit(cfg.candidates)
        )
        text_ids = [int(r[0]) for r in text_rows.all()]

    vector_ids: list[int] = []
    similarity: dict[int, float] = {}
    if mode in ("hybrid", "vector"):
        vec = (await asyncio.to_thread(embedder.embed, [q]))[0]
        distance = RagChunk.embedding.cosine_distance(vec)
        vec_rows = await session.execute(
            select(RagChunk.id, distance)
            .join(RagDocument, RagDocument.id == RagChunk.document_id)
            .where(*base)
            .order_by(distance, RagChunk.id)
            .limit(cfg.candidates)
        )
        for chunk_id, dist in vec_rows.all():
            similarity[int(chunk_id)] = 1.0 - float(dist)
        vector_ids = [cid for cid in similarity if similarity[cid] >= cfg.min_similarity]

    fused = reciprocal_rank_fusion([text_ids, vector_ids], k=cfg.rrf_k)[: cfg.limit]
    if not fused:
        return []
    ids = [cid for cid, _ in fused]
    rows = {
        c.id: (c, d)
        for c, d in (
            await session.execute(
                select(RagChunk, RagDocument)
                .join(RagDocument, RagDocument.id == RagChunk.document_id)
                .where(RagChunk.id.in_(ids))
            )
        ).all()
    }
    text_rank = {cid: i for i, cid in enumerate(text_ids, start=1)}
    vector_rank = {cid: i for i, cid in enumerate(vector_ids, start=1)}
    out = []
    for cid, score in fused:
        chunk, doc = rows[cid]
        out.append(
            RetrievedChunk(
                chunk_id=cid,
                document_id=doc.id,
                source_type=doc.source_type,
                source_ref=doc.source_ref,
                title=doc.title,
                url=doc.url,
                text=chunk.text,
                score=score,
                text_rank=text_rank.get(cid),
                vector_rank=vector_rank.get(cid),
                similarity=similarity.get(cid),
            )
        )
    return out
