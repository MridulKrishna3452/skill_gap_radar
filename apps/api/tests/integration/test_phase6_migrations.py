"""Phase 6 migrations (0010-0012): the downgrade works, the upgrade restores the schema, and the
models match the migrations. Runs against the test database only."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.integration
API_DIR = Path(__file__).resolve().parents[2]
PHASE6_TABLES = {
    "forecast_runs",
    "skill_forecasts",
    "forecast_points",
    "rag_documents",
    "rag_chunks",
    "assistant_consents",
    "assistant_sessions",
    "assistant_messages",
    "assistant_usage",
}


def alembic(*args: str) -> subprocess.CompletedProcess[str]:
    # DATABASE_URL comes from the integration fixture's environment; nothing is printed.
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args],
        cwd=API_DIR,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )


async def tables(test_db_url: str) -> set[str]:
    engine = create_async_engine(test_db_url)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return {r[0] for r in rows.all()}
    finally:
        await engine.dispose()


async def test_phase_6_migrations_round_trip_and_match_the_models(test_db_url: str) -> None:
    assert await tables(test_db_url) >= PHASE6_TABLES

    down = alembic("downgrade", "0009")
    try:
        assert down.returncode == 0, down.stderr[-800:]
        remaining = await tables(test_db_url)
        assert not (PHASE6_TABLES & remaining)  # every Phase 6 table is gone
        assert {"learning_roadmaps", "skill_demand_monthly", "posting_embeddings"} <= remaining
    finally:
        up = alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr[-800:]
    assert await tables(test_db_url) >= PHASE6_TABLES

    check = alembic("check")
    assert check.returncode == 0, (check.stdout + check.stderr)[-1200:]
    head = alembic("current")
    assert "0013" in head.stdout + head.stderr
