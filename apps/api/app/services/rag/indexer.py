"""Keep the corpus equal to the eligible sources: add new, re-embed changed, delete stale.

Idempotent: a second run over unchanged sources writes nothing. A source that stops being
eligible (resource disabled, curriculum superseded, posting removed) loses its chunks here, and
is also filtered at query time (sources.eligible_clause) in the meantime.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import RagChunk, RagDocument
from app.services.matching.embeddings import Embedder
from app.services.rag.sources import DesiredDocument, desired_documents

logger = logging.getLogger(__name__)
EMBED_BATCH = 64


@dataclass
class IndexStats:
    added: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0
    chunks_written: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "added": self.added,
            "updated": self.updated,
            "removed": self.removed,
            "unchanged": self.unchanged,
            "chunks_written": self.chunks_written,
        }


async def _embed(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start : start + EMBED_BATCH]
        vectors.extend(await asyncio.to_thread(embedder.embed, batch))
    return vectors


async def reindex(
    factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    source_types: Sequence[str] | None = None,
) -> IndexStats:
    """Sync the corpus with the eligible sources in the database (and the help pages)."""
    async with factory() as session:
        desired = await desired_documents(session, source_types)
    return await sync_documents(factory, embedder, desired)


async def sync_documents(
    factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    desired: dict[str, list[DesiredDocument]],
    *,
    prune: bool = True,
) -> IndexStats:
    """Make the stored documents of each type in `desired` exactly equal to it. With
    `prune=False` nothing is ever deleted: documents are only added or updated (used by the
    evaluation harness, which must not remove real corpus content)."""
    stats = IndexStats()
    async with factory() as session:
        existing = {
            (d.source_type, d.source_ref): d
            for d in (
                await session.scalars(
                    select(RagDocument).where(RagDocument.source_type.in_(desired))
                )
            ).all()
        }
    model = embedder.model_name
    wanted_keys = {(d.source_type, d.source_ref) for docs in desired.values() for d in docs}

    todo: list[tuple[DesiredDocument, int | None, list[str]]] = []
    for docs in desired.values():
        for doc in docs:
            current = existing.get((doc.source_type, doc.source_ref))
            if current is not None and current.content_hash == doc.content_hash(model):
                stats.unchanged += 1
                continue
            chunks = doc.chunks
            if not chunks:
                continue
            todo.append((doc, current.id if current else None, chunks))

    flat = [c for _, _, chunks in todo for c in chunks]
    vectors = (
        await _embed(embedder, [f"{d.title}. {c}" for d, _, cs in todo for c in cs]) if flat else []
    )

    async with factory() as session:
        stale = [d.id for key, d in existing.items() if prune and key not in wanted_keys]
        if stale:
            await session.execute(delete(RagDocument).where(RagDocument.id.in_(stale)))
            stats.removed = len(stale)
        replaced = [old for _, old, _ in todo if old is not None]
        if replaced:
            await session.execute(delete(RagDocument).where(RagDocument.id.in_(replaced)))
        cursor = 0
        for doc, old, chunks in todo:
            row = RagDocument(
                source_type=doc.source_type,
                source_ref=doc.source_ref,
                title=doc.title[:500],
                url=doc.url,
                content_hash=doc.content_hash(model),
                embedding_model=model,
            )
            session.add(row)
            await session.flush()
            for position, text in enumerate(chunks):
                session.add(
                    RagChunk(
                        document_id=row.id, position=position, text=text, embedding=vectors[cursor]
                    )
                )
                cursor += 1
            stats.chunks_written += len(chunks)
            if old is None:
                stats.added += 1
            else:
                stats.updated += 1
        await session.commit()
    logger.info("RAG reindex: %s", stats.as_dict())
    return stats
