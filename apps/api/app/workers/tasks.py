"""Celery tasks. Each is idempotent: re-running it after a crash gives the same end state."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models import IngestionRun, JobSource
from app.services.analytics.demand import refresh_monthly_demand
from app.services.cowork import compare_session, generate_suggestions
from app.services.cowork_mock import mock_model_call
from app.services.curriculum.service import parse_document
from app.services.extraction.service import extract_pending, mark_stale
from app.services.forecasting.service import run_forecast
from app.services.ingestion.adzuna import AdzunaConnector
from app.services.ingestion.base import IngestionConfigError
from app.services.ingestion.runner import execute_run
from app.services.matching.embeddings import get_embedder
from app.services.matching.service import embed_pending_postings
from app.services.rag.indexer import reindex
from app.services.resume import feedback
from app.services.resume.service import process_resume
from app.workers.celery_app import celery_app
from app.workers.db import run_with_db

logger = logging.getLogger(__name__)


@celery_app.task(name="system.ping")
def ping() -> dict[str, str]:
    return {"status": "ok", "at": datetime.now(tz=UTC).isoformat()}


async def _refresh(factory: async_sessionmaker[AsyncSession]) -> int:
    async with factory() as session:
        rows = await refresh_monthly_demand(session)
        await session.commit()
    return rows


async def _embed(factory: async_sessionmaker[AsyncSession]) -> int | None:
    """Embed new or changed postings. A failure (e.g. the model files cannot be loaded) is
    logged and does not fail the caller: analytics do not depend on embeddings."""
    try:
        return await embed_pending_postings(factory, get_embedder(get_settings()))
    except Exception:
        logger.exception("Embedding postings failed; matching will use older vectors")
        return None


async def ingest_and_process(
    factory: async_sessionmaker[AsyncSession], run_id: int
) -> dict[str, Any]:
    """Fetch, store, extract skills from new postings, refresh the demand series."""
    async with factory() as session:
        run = await session.get(IngestionRun, run_id)
        if run is None:
            raise LookupError(f"ingestion run {run_id} not found")
        source = await session.scalar(select(JobSource).where(JobSource.id == run.source_id))
        if source is None:
            raise RuntimeError("source disappeared during processing")
        if source.key != "adzuna":
            raise IngestionConfigError(f"No queued connector for source '{source.key}'")
    connector = AdzunaConnector(get_settings())
    counts = await execute_run(factory, run_id, connector)
    extracted = await extract_pending(factory)
    demand_rows = await _refresh(factory)
    embedded = await _embed(factory)
    return {
        "run_id": run_id,
        "embedded": embedded,
        "inserted": counts.inserted,
        "duplicates": counts.duplicates,
        "errors": counts.errors,
        "extracted": extracted,
        "demand_rows": demand_rows,
    }


@celery_app.task(name="ingestion.run")
def ingestion_run(run_id: int) -> dict[str, Any]:
    return run_with_db(lambda f: ingest_and_process(f, run_id))


@celery_app.task(name="extraction.extract_pending")
def extraction_pending() -> dict[str, int]:
    async def body(factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
        done = await extract_pending(factory)
        return {"extracted": done, "demand_rows": await _refresh(factory)}

    return run_with_db(body)


@celery_app.task(name="extraction.reextract_stale")
def extraction_reextract_stale() -> dict[str, int]:
    """After a taxonomy or calibration change: re-extract postings from older versions."""

    async def body(factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
        async with factory() as session:
            marked = await mark_stale(session)
            await session.commit()
        done = await extract_pending(factory)
        return {"marked": marked, "extracted": done, "demand_rows": await _refresh(factory)}

    return run_with_db(body)


@celery_app.task(name="analytics.refresh_demand")
def analytics_refresh_demand() -> dict[str, int]:
    return {"rows": run_with_db(_refresh)}


@celery_app.task(name="curriculum.parse_document")
def curriculum_parse_document(document_id: int) -> dict[str, Any]:
    async def body(factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
        doc = await parse_document(factory, document_id, get_settings())
        return {"document_id": doc.id, "status": doc.status, "units": doc.units_parsed}

    return run_with_db(body)


@celery_app.task(name="matching.embed_postings")
def matching_embed_postings() -> dict[str, int | None]:
    return {"embedded": run_with_db(_embed)}


# Parsing untrusted files: a hard time limit kills the worker child if a parser hangs, on top
# of the in-process timeout in process_resume.
@celery_app.task(name="resume.process", soft_time_limit=180, time_limit=240)
def resume_process(resume_id: str) -> dict[str, Any]:
    async def body(factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
        settings = get_settings()
        resume = await process_resume(
            factory,
            uuid.UUID(resume_id),
            settings,
            get_embedder(settings),
            feedback.make_client(settings),
        )
        return {"resume_id": str(resume.id), "status": resume.status}

    return run_with_db(body)


@celery_app.task(name="cowork.compare", soft_time_limit=120, time_limit=150)
def cowork_compare(session_id: str) -> dict[str, Any]:
    """Build a deterministic, evidence-anchored resume/posting comparison."""
    return run_with_db(lambda factory: compare_session(factory, uuid.UUID(session_id)))


@celery_app.task(name="cowork.suggestions", soft_time_limit=70, time_limit=80)
def cowork_suggestions(session_id: str) -> dict[str, Any]:
    """Generate consent-gated suggestions without logging resume or job content."""
    settings = get_settings()
    model_call = mock_model_call(settings)
    return run_with_db(
        lambda factory: generate_suggestions(
            factory, uuid.UUID(session_id), settings, model_call=model_call
        )
    )


@celery_app.task(name="forecast.run", soft_time_limit=3300, time_limit=3600)
def forecast_run(trigger: str = "scheduled") -> dict[str, Any]:
    """Refresh the demand series from stored postings, then forecast it. Reads the database
    only (no external API) and is a no-op when nothing changed since the last run."""
    settings = get_settings()

    async def body(factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
        await _refresh(factory)
        return await run_forecast(
            factory, settings, trigger="scheduled" if trigger == "scheduled" else "manual"
        )

    return run_with_db(body)


@celery_app.task(name="rag.reindex", soft_time_limit=1500, time_limit=1700)
def rag_reindex() -> dict[str, int]:
    """Rebuild the assistant's search index from shared sources. Idempotent."""

    async def body(factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
        return (await reindex(factory, get_embedder(get_settings()))).as_dict()

    return run_with_db(body)
